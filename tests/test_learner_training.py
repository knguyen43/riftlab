import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

from scripts.farm_io import atomic_json
from scripts.learner_training import optimize, SamplingMeter, finite_state, controller_hashes, make_pool
from tests.test_fresh_learning import profile as fresh_profile


def profile():
    config = fresh_profile()
    config['initialization']['learner_continuation'] = {'source_iteration': 895, 'actor': 'champion',
        'update_policy': 'all_finite_updates', 'controller_sources': controller_hashes()}
    return config


class LearnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): torch.set_num_threads(1)

    def test_validation_regression_keeps_all_updates_and_matching_adam(self):
        from riftlab_adaptive import runtime
        from riftlab_stable.runtime import Settings as Base
        from riftlab_adaptive.runtime import Settings
        train = [{'seed': 999, 'iteration': 896, 'rows': [0]*8}, {'seed': 998, 'iteration': 895, 'rows': [0]*4}]
        fresh = [{'seed': i, 'iteration': 896, 'rows': [0]} for i in range(24)]
        history = [{'seed': 100+i, 'iteration': 895, 'rows': [0]} for i in range(24)]
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory); config = profile(); atomic_json(run/'config.json', config)
            model = torch.nn.Linear(1, 1, bias=False)
            with torch.no_grad(): model.weight.zero_()
            optimizer = torch.optim.AdamW(model.parameters()); optimizer.state[model.weight] = {'step': torch.tensor(0.)}
            def measured(model, groups, epsilon):
                loss = .5+float(model.weight.item())
                return {'nll': loss, 'policy_ce': loss, 'selection_joint': 2*loss}
            def accelerated(model, optimizer, rows, *, steps, batch_size, rng, deadline):
                for _ in range(steps): rng.integers(0, len(rows), size=min(batch_size, len(rows)))
                with torch.no_grad(): model.weight.add_(steps)
                optimizer.state[model.weight]['step'].add_(steps)
                return {'steps': steps, 'samples': len(rows), 'policy_loss': 1., 'value_loss': 1.,
                        'total_loss': 2., 'gradient_norm': 1., 'backend': 'fixture', 'device': 'cpu'}
            rng = np.random.default_rng(8); expected = np.random.default_rng(8)
            for _ in range(256): expected.integers(0, 12, size=12)
            ctx = {'run': run, 'iteration': 896, 'source_iteration': 359, 'training': config['training'], 'provenance': config['provenance']}
            with patch.object(runtime, 'BASE', Base(value_smoothing=0)), patch.object(runtime, 'SETTINGS', Settings()), \
                 patch.object(runtime, 'CONTEXT', ctx), patch('riftlab_stable.validation.split_replay', return_value=(train, fresh)), \
                 patch('riftlab_canonical.validation.load_bank', return_value=(history, {})), \
                 patch('riftlab_canonical.validation.update_bank'), patch('riftlab_selection.training.metrics', side_effect=measured), \
                 patch('riftlab_accel.training.optimize', side_effect=accelerated):
                result = optimize(model, optimizer, [], steps=256, batch_size=64, rng=rng)
            self.assertEqual(model.weight.item(), 256); self.assertEqual(optimizer.state[model.weight]['step'].item(), 256)
            self.assertEqual(result['applied_steps'], 256); self.assertFalse(result['validation']['guard_enabled'])
            self.assertTrue(result['validation']['diagnostic_only'])
            self.assertGreater(result['validation']['retained']['nll'], result['validation']['before']['nll'])
            self.assertEqual(result['data_usage']['sample_presentations'], 3072)
            self.assertEqual(result['data_usage']['new_training_positions'], 8)
            self.assertEqual(result['data_usage']['unique_new_positions_sampled'], 8)
            self.assertEqual(rng.bit_generator.state, expected.bit_generator.state)

    def test_nonfinite_model_and_adam_are_rejected(self):
        model = torch.nn.Linear(1, 1); optimizer = torch.optim.AdamW(model.parameters())
        with torch.no_grad(): model.weight.fill_(float('nan'))
        with self.assertRaisesRegex(ValueError, 'Non-finite'): finite_state(model, optimizer)
        with torch.no_grad(): model.weight.fill_(0)
        optimizer.state[model.weight] = {'exp_avg': torch.tensor([float('inf')])}
        with self.assertRaisesRegex(ValueError, 'Non-finite'): finite_state(model, optimizer)

    def test_spawned_latest_actor_is_frozen_and_does_not_read_champion(self):
        from riftlab_noise.runtime import activated, provenance_for
        from riftlab_accel.runtime import execution_settings
        from riftlab_stable.runtime import Settings as Base
        from riftlab_adaptive.runtime import Settings
        from riftlab_canonical.network import make_network, load_checkpoint
        from riftlab_farm.pool import model_hash
        from riftlab_canonical import game
        from riftbound_zero.train import TrainingConfig
        execution = execution_settings('cpu'); base = Base(value_smoothing=0); adaptive = Settings()
        cfg = TrainingConfig(games=2, simulations=2, max_decisions=8, hidden=8, blocks=0, torch_threads=1)
        with tempfile.TemporaryDirectory() as directory, activated(execution, base, adaptive, noise_fraction=.1):
            run = Path(directory)
            # Reading this deliberately invalid manifest would fail immediately.
            atomic_json(run/'champion.json', {'bad': 'manifest'})
            model = make_network(hidden=8, blocks=0, seed=9); expected_hash = model_hash(model)
            provenance = provenance_for(game, {'max_turns': 200}, execution, base, adaptive, noise_fraction=.1)
            with make_pool('latest', 2, 1, execution, base, adaptive, run, noise_fraction=.1) as pool:
                jobs = pool.jobs(run/'farm/iter_0002', model, cfg, game.__name__, {'max_turns': 200}, provenance, 2, 1e99)
                frozen, _ = load_checkpoint(jobs[0]['checkpoint'], provenance=provenance)
                self.assertEqual(model_hash(frozen), expected_hash)
                with torch.no_grad(): next(model.parameters()).add_(1)
                results = list(pool.collect(jobs))
            self.assertEqual(len(results), 2)
            for result in results:
                self.assertEqual(result['actor'], {'kind': 'latest', 'iteration': 1, 'weights_sha256': expected_hash})
                self.assertEqual(result['farm']['model_sha256'], expected_hash)
            self.assertNotEqual(model_hash(model), expected_hash)

    def test_critic_observer_does_not_change_search_or_root_state(self):
        from riftlab_canonical.game import Game
        from riftlab_canonical.network import make_network
        from scripts.checkpoint_io import Evaluator
        from riftlab_fastplay.search import search
        from scripts.critic_view_audit import observe_leaves
        game=Game(seed=71,config={'max_turns':200});model=make_network(hidden=8,blocks=0,seed=9);query=Evaluator(model)
        before=game.encode(game.to_move).copy()
        control=search(game,query,simulations=8,seed=22)
        rows=[]
        with observe_leaves(model,game.to_move,rows):observed=search(game,query,simulations=8,seed=22)
        self.assertTrue(rows)
        np.testing.assert_array_equal(control.visits,observed.visits)
        np.testing.assert_array_equal(control.policy,observed.policy)
        np.testing.assert_array_equal(before,game.encode(game.to_move))

    def test_pair_statistics_count_pairs_and_exclude_incomplete_pairs(self):
        from scripts.paired_model_compare import summarize
        def record(a,b,failed=False):
            return {'games':[{'network_seat':0,'outcome':[a,1-a],'status':'completed'},
                             {'network_seat':1,'outcome':[1-b,b],'status':'failed' if failed else 'completed'}]}
        result=summarize([record(1,1),record(1,0),record(1,0,True)],3)
        self.assertEqual(result['complete_pairs'],2);self.assertEqual(result['scored_games'],4)
        self.assertEqual(result['candidate_score'],.75);self.assertEqual(result['one_sided_sign_p'],.5)
        self.assertEqual(result['failed_games'],1)
        tied=summarize([record(1,0)],1)
        self.assertIsNone(tied['paired_bootstrap95']);self.assertEqual(tied['hoeffding95'],[0.,1.])


class MigrationTests(unittest.TestCase):
    def test_fresh_source_and_experiment_clone_preserve_every_state(self):
        from tests import test_value_objective as fixtures
        from riftlab_canonical.network import make_network,save_checkpoint,load_checkpoint
        from riftlab_canonical.data import write_shard
        from riftlab_canonical.validation import store_game
        from riftlab_stable.validation import holdout_seeds
        from riftlab_stable.champion import publish
        from scripts.elo_ladder import Ladder,file_sha
        from scripts.evaluate_strength import input_model
        from scripts.track_elo import make_batch
        from tests.test_elo import pair
        from scripts.fresh_learning import controller_hashes as fresh_hashes
        from scripts.selfplay_budget import controller_hashes as selfplay_hashes
        from scripts.search_budget import controller_hashes as search_hashes
        from scripts.learner_training import initialize,verify_profile
        import random
        fixture=fixtures.ValueObjectiveTests();config=fixture.config();cfg=config['training'];p=config['provenance']
        cfg.update(simulations=32,evaluate_simulations=32)
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'source';control=Path(directory)/'control';experiment=Path(directory)/'experiment'
            source.mkdir();(source/'records').mkdir();rows=[];records=[];groups=[]
            for seed in [cfg['seed']+2_000_000+i for i in range(2)]:
                samples,record=fixture.game(seed,p['game_config']);rows.extend(samples);records.append(record)
                groups.append({'seed':seed,'iteration':2,'rows':samples})
            (source/'records/iter_0002.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records))
            write_shard(source/'data/iter_0002.npz',rows,p)
            reserved=next(iter(holdout_seeds(cfg['seed'],2,2,1)));index=next(i for i,g in enumerate(groups) if g['seed']==reserved)
            item=store_game(source,groups[index],records[index],p,'selfplay')
            atomic_json(source/'canonical-bootstrap.json',{'seeds':[]})
            atomic_json(source/'validation/bank.json',{'version':2,'origin':1,'provenance':p,'games':[item],'seen':[reserved]})
            init={'source_iteration':1,'reference_iteration':1,'validation_origin_iteration':1,'optimizer_steps':1,
                  'bootstrap_sha256':file_sha(source/'canonical-bootstrap.json'),
                  'search_budget_continuation':{'selfplay_simulations':32,'evaluation_simulations':32,'controller_sources':search_hashes()},
                  'selfplay_budget_continuation':{'source_iteration':1,'controller_sources':selfplay_hashes(),'game_budgets':[{'from_iteration':1,'games':2}]},
                  'fresh_learning_continuation':{'source_iteration':1,'train_steps':cfg['train_steps'],'fresh_validation_games':1,'controller_sources':fresh_hashes()}}
            config.update(format='riftbound-zero-reference-run',version=1,initialization=init)
            metric={'iteration':2,'training':{'accepted_steps':0,'steps':2}}
            atomic_json(source/'config.json',config);atomic_json(source/'farm-init.json',init)
            atomic_json(source/'summary.json',{'status':'complete','latest_iteration':2,'metrics':[metric],
                        'provenance':p,'initialization':init,'latest_checkpoint':'models/iter_0002.pt'})
            (source/'metrics.jsonl').write_text(json.dumps(metric)+'\n')
            model=make_network(hidden=8,blocks=0,seed=4);opt=torch.optim.AdamW(model.parameters(),lr=cfg['learning_rate'])
            sum(v.square().sum() for v in model.parameters()).backward();opt.step()
            rng={'python':random.Random(4).getstate(),'numpy':np.random.default_rng(4).bit_generator.state,'torch':torch.get_rng_state()}
            for i in [1,2]:save_checkpoint(source/f'models/iter_{i:04d}.pt',model,provenance=p,iteration=i,optimizer=opt,rng_state=rng)
            publish(source,1,{'kind':'fixture'});candidate=input_model(source/'models/iter_0002.pt');opponent=input_model(source/'models/iter_0001.pt')
            ladder=Ladder(source,candidate,32);ladder.add_pair(pair(30),candidate,None)
            pending=make_batch(ladder,candidate,[opponent],4,random_pairs=4)
            originals={str(x.relative_to(source)):file_sha(x) for x in source.rglob('*') if x.is_file() and x.name!='.train.lock'}
            first=initialize(source,control,actor='champion');second=initialize(control,experiment,actor='latest')
            self.assertEqual(second['replay_validation'],'matching previously verified hashes')
            for run,actor in [(control,'champion'),(experiment,'latest')]:
                changed=json.loads((run/'config.json').read_text());self.assertEqual(verify_profile(changed)['actor'],actor)
                self.assertEqual(changed['training'],cfg);self.assertEqual(changed['provenance'],p)
                self.assertEqual(changed['initialization']['fresh_learning_continuation']['source_iteration'],1)
                _,old=load_checkpoint(source/'models/iter_0002.pt');_,new=load_checkpoint(run/'models/iter_0002.pt')
                for key in ['state_dict','optimizer','rng_state']:fixtures.equal_tree(self,old[key],new[key])
                for name in ['data/iter_0002.npz','records/iter_0002.jsonl','validation/bank.json','metrics.jsonl']:
                    self.assertEqual(file_sha(source/name),file_sha(run/name))
                state=json.loads((run/'elo'/ladder.pool/'state.json').read_text())
                self.assertEqual(state['pending_batch'],pending['id']);self.assertEqual(state['matches'],ladder.state['matches'])
                for info in state['models'].values():self.assertTrue(Path(info['path']).is_relative_to(run))
                self.assertTrue((run/'learner-ready.json').exists());self.assertFalse((run/'fresh-ready.json').exists())
            for name,sha in originals.items():self.assertEqual(file_sha(source/name),sha)


class CampaignTests(unittest.TestCase):
    def test_unowned_or_running_trainer_is_never_restarted(self):
        from scripts.learner_campaign import resume_control
        with patch('scripts.learner_campaign.start_logged') as start:
            self.assertIsNone(resume_control(Path('unused'),authorized=False));start.assert_not_called()
            with patch('scripts.learner_campaign.trainer_running',return_value=True):
                self.assertIsNone(resume_control(Path('unused'),authorized=True));start.assert_not_called()

    def test_comparison_requires_both_audits_and_the_bounded_candidate(self):
        from scripts.learner_campaign import prerequisites_complete
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);candidate=root/'arm';out=root/'campaign';(candidate/'models').mkdir(parents=True)
            self.assertFalse(prerequisites_complete(out,candidate,3))
            (candidate/'models/iter_0003.pt').write_bytes(b'fixture')
            atomic_json(out/'reuse-audit/summary.json',{'status':'complete'})
            atomic_json(out/'critic-audit/summary.json',{'status':'running'})
            self.assertFalse(prerequisites_complete(out,candidate,3))
            atomic_json(out/'critic-audit/summary.json',{'status':'complete'})
            self.assertTrue(prerequisites_complete(out,candidate,3))

    def test_complete_campaign_is_sequential_and_releases_resume_ownership(self):
        import sys
        from types import SimpleNamespace
        from scripts.learner_campaign import main
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);control=root/'control';candidate=root/'candidate';out=root/'campaign'
            for run,actor in [(control,'champion'),(candidate,'latest')]:
                atomic_json(run/'config.json',{'training':{},'actor':actor})
                atomic_json(run/'summary.json',{'status':'complete','latest_iteration':12 if actor=='champion' else 10})
            active={'control':True,'candidate':False,'elo':True};calls=[]
            def running(run):
                if (run/'STOP').exists():
                    active[run.name]=False;(run/'STOP').unlink()
                return active[run.name]
            def elo(run):
                if (run/'elo/STOP').exists():active['elo']=False;(run/'elo/STOP').unlink()
                return active['elo']
            def checkpoint(run,i):
                path=run/f'models/iter_{i:04d}.pt';path.parent.mkdir(exist_ok=True)
                torch.save({'extra':{'metrics':{'seconds':10.,'selfplay':{'completed':128,
                    'pool':{'fastplay':{'performed_simulations':1000}}},
                    'training':{'seconds':1.,'applied_steps':256,'data_usage':{'new_training_positions':100,
                    'sample_presentations':16384}}}}},path)
            for i in [11,12]:checkpoint(control,i)
            def start(script,args,folder,prefix):
                calls.append((script,list(map(str,args))))
                if script=='update_budget_audit.py':
                    self.assertFalse(active['control']);self.assertFalse(active['elo'])
                    atomic_json(out/'reuse-audit/summary.json',{'status':'complete'})
                elif script=='critic_view_audit.py':atomic_json(out/'critic-audit/summary.json',{'status':'complete'})
                elif script=='train_learner.py' and '--iterations' in args:
                    self.assertFalse(active['control']);self.assertFalse(active['elo'])
                    for i in [11,12]:checkpoint(candidate,i)
                elif script=='train_learner.py':active['control']=True
                elif script=='paired_model_compare.py':
                    self.assertTrue(active['control']);self.assertFalse(active['elo'])
                    self.assertEqual(str(args[args.index('--workers')+1]),'2')
                    atomic_json(out/'comparison/summary.json',{'status':'complete','results':{'scored_games':128}})
                elif script=='track_elo.py':active['elo']=True
                return SimpleNamespace(poll=lambda:0,returncode=0),{'pid':1,'stderr':'fixture'}
            def verify(config):return {'actor':config['actor'],'source_iteration':10,'parent_checkpoint_sha256':'same'}
            argv=['campaign','--control',str(control),'--candidate',str(candidate),'--output',str(out)]
            with patch.object(sys,'argv',argv),patch('scripts.learner_training.verify_profile',side_effect=verify), \
                 patch('scripts.learner_campaign.trainer_running',side_effect=running), \
                 patch('scripts.learner_campaign.elo_running',side_effect=elo), \
                 patch('scripts.learner_campaign.start_logged',side_effect=start):
                main()
                state=json.loads((out/'status.json').read_text())
                self.assertEqual(state['phase'],'complete');self.assertFalse(state['paused_by_campaign'])
                self.assertFalse(state['elo_paused_by_campaign'])
                self.assertTrue(active['control']);self.assertTrue(active['elo'])
                before=len(calls);main();self.assertEqual(len(calls),before)
            self.assertEqual([x[0] for x in calls],['update_budget_audit.py','critic_view_audit.py','train_learner.py',
                             'train_learner.py','paired_model_compare.py','track_elo.py'])

    def test_comparison_seeds_cannot_reuse_elo_or_training(self):
        from scripts.paired_model_compare import check_fresh_seeds
        with tempfile.TemporaryDirectory() as directory:
            run=Path(directory)
            atomic_json(run/'config.json',{'training':{'seed':1203,'games':128}})
            atomic_json(run/'summary.json',{'latest_iteration':900})
            atomic_json(run/'elo/pool/state.json',{'matches':{'one':{'seed':999_000_000_000}}})
            with self.assertRaises(ValueError):check_fresh_seeds(run,{900_001_204})
            with self.assertRaises(ValueError):check_fresh_seeds(run,{999_000_000_000})
            check_fresh_seeds(run,{9_972_649_000_000_000})


if __name__ == '__main__': unittest.main()
