"""Whole-game isolation, exact rollback, retained actors and continuation checks."""
import copy
import importlib.util
import os
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

from riftbound_zero.network import make_network,Evaluator,load_checkpoint
from riftbound_zero.train import TrainingConfig,episode,read_shard
from riftlab_accel.runtime import execution_settings
from riftlab_accel.training import optimize as accelerated_optimize
from riftlab_stable import runtime
from riftlab_stable.champion import paired_evidence,read_champion,checkpoint,maybe_promote
from riftlab_stable.training import smoothed_rows,optimize
from riftlab_stable.validation import holdout_seeds,split_replay,value_metrics
import farm_fixture


class StabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):torch.set_num_threads(1)

    def execution(self):return execution_settings('cpu',max_batch=8,wait_ms=1)

    def rows(self):
        model=make_network(hidden=8,blocks=0,seed=3)
        return episode(farm_fixture.Game,Evaluator(model),seed=12,simulations=2,max_decisions=20)['samples']

    def test_smoothing_changes_only_training_value_copies(self):
        rows=self.rows();before=copy.deepcopy(rows);actual=smoothed_rows(rows,.1)
        for a,b,c in zip(rows,before,actual):
            np.testing.assert_array_equal(a['value'],b['value'])
            np.testing.assert_allclose(c['value'],.9*b['value']+.05)
            self.assertIs(a['policy'],c['policy']);self.assertIs(a['x'],c['x'])
            self.assertIsNot(a['value'],c['value'])

    def test_seed_split_is_outcome_independent_and_inherited_games_never_unseen(self):
        cfg={'replay_iterations':3,'seed':230,'games':4}
        with tempfile.TemporaryDirectory() as folder:
            run=Path(folder);(run/'data').mkdir();(run/'records').mkdir();rows=[]
            for i in range(1,4):
                (run/'data'/f'iter_{i:04d}.npz').touch();records=[]
                for n in range(4):
                    seed=230+i*1_000_000+n
                    records.append({'status':'completed','seed':seed,'trace':[{},{}]})
                    rows.extend([{'seed':seed},{'seed':seed}])
                (run/'records'/f'iter_{i:04d}.jsonl').write_text('\n'.join(json.dumps(r) for r in records))
            context={'run':run,'iteration':3,'training':cfg,'source_iteration':1}
            train,heldout=split_replay(context,rows,1)
            self.assertEqual(len(heldout),2);self.assertEqual(len(train),10)
            self.assertTrue(all(g['iteration']>1 for g in heldout))
            self.assertFalse({g['seed'] for g in train}&{g['seed'] for g in heldout})
            for group in heldout:self.assertIn(group['seed'],holdout_seeds(230,group['iteration'],4,1))
            with self.assertRaisesRegex(ValueError,'Unassigned'):split_replay(context,rows+[{}],1)
            with self.assertRaises(ValueError):holdout_seeds(230,1,4,4)

    def test_guard_rolls_back_weights_and_optimizer_but_advances_sampling_rng(self):
        rows=self.rows();model=make_network(hidden=8,blocks=0,seed=3)
        optimizer=torch.optim.AdamW(model.parameters(),lr=.001)
        settings=runtime.Settings(holdout_games=1,minimum_validation_games=1)
        with runtime.activated(self.execution(),settings):
            accelerated_optimize(model,optimizer,rows,steps=2,batch_size=4,rng=np.random.default_rng(7))
            weights=copy.deepcopy(model.state_dict());state=copy.deepcopy(optimizer.state_dict())
            rng=np.random.default_rng(19);old_rng=copy.deepcopy(rng.bit_generator.state)
            runtime.set_context(Path('.'),1,{},0)
            groups=[{'rows':rows}]
            with patch('riftlab_stable.training.split_replay',return_value=(groups,groups)),patch(
                    'riftlab_stable.training.value_metrics',side_effect=[{'nll':.2},{'nll':.5}]):
                result=optimize(model,optimizer,rows,steps=3,batch_size=4,rng=rng)
            self.assertFalse(result['accepted_update']);self.assertEqual(result['steps'],3)
            self.assertEqual(result['accepted_steps'],0);self.assertNotEqual(old_rng,rng.bit_generator.state)
            for key,value in weights.items():self.assertTrue(torch.equal(value,model.state_dict()[key]))
            current=optimizer.state_dict()
            self.assertEqual(state['param_groups'],current['param_groups'])
            for key,values in state['state'].items():
                for name,value in values.items():self.assertTrue(torch.equal(value,current['state'][key][name]))
            self.assertTrue(all(p is q for p,q in zip(model.parameters(),optimizer.param_groups[0]['params'])))

    def test_game_weighted_validation_uses_hard_outcomes(self):
        model=make_network(hidden=8,blocks=0,seed=3);rows=self.rows()
        a=value_metrics(model,[{'rows':rows}]);b=value_metrics(model,[{'rows':rows*3}])
        self.assertAlmostEqual(a['nll'],b['nll'],places=7)
        self.assertTrue(np.isfinite(a['nll']));self.assertEqual(a['games'],1)

    @unittest.skipUnless(importlib.util.find_spec('torch_directml'),'DirectML environment required')
    def test_real_directml_smoothed_updates_match_cpu_and_rejection_restores_state(self):
        # DirectML must register before PyTorch initializes its autograd engine.
        # Run in a fresh process, as the real trainer does, independent of which
        # CPU-backward tests unittest happened to execute first.
        if os.environ.get('RIFTLAB_DIRECTML_TEST_CHILD')!='1':
            import subprocess,sys
            code="""
import os,sys,unittest,torch_directml
torch_directml.device(0)
os.environ['RIFTLAB_DIRECTML_TEST_CHILD']='1'
sys.path.insert(0,'tests')
suite=unittest.defaultTestLoader.loadTestsFromName('test_stability.StabilityTests.test_real_directml_smoothed_updates_match_cpu_and_rejection_restores_state')
result=unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(not result.wasSuccessful())
"""
            result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=90)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            return
        rows=self.rows();a=make_network(hidden=8,blocks=0,seed=3);b=copy.deepcopy(a)
        oa=torch.optim.AdamW(a.parameters(),lr=.001);ob=torch.optim.AdamW(b.parameters(),lr=.001)
        groups=[{'rows':rows}];settings=runtime.Settings(holdout_games=1,minimum_validation_games=2)
        with runtime.activated(self.execution(),settings):
            accelerated_optimize(a,oa,smoothed_rows(rows,.1),steps=3,batch_size=4,rng=np.random.default_rng(7))
        with runtime.activated(execution_settings('directml'),settings):
            runtime.set_context(Path('.'),1,{},0)
            with patch('riftlab_stable.training.split_replay',return_value=(groups,groups)):
                result=optimize(b,ob,rows,steps=3,batch_size=4,rng=np.random.default_rng(7))
            self.assertTrue(result['accepted_update']);self.assertEqual(result['accepted_steps'],3)
            for key,value in a.state_dict().items():torch.testing.assert_close(value,b.state_dict()[key],atol=3e-6,rtol=3e-5)
            weights=copy.deepcopy(b.state_dict());state=copy.deepcopy(ob.state_dict())
            runtime.configure(runtime.Settings(holdout_games=1,minimum_validation_games=1))
            with patch('riftlab_stable.training.split_replay',return_value=(groups,groups)),patch(
                    'riftlab_stable.training.value_metrics',side_effect=[{'nll':.1},{'nll':.9}]):
                rejected=optimize(b,ob,rows,steps=2,batch_size=4,rng=np.random.default_rng(8))
            self.assertEqual(rejected['accepted_steps'],0)
            for key,value in weights.items():self.assertTrue(torch.equal(value,b.state_dict()[key]))
            for key,values in state['state'].items():
                for name,value in values.items():self.assertTrue(torch.equal(value,ob.state_dict()['state'][key][name]))

    def test_promotion_counts_seed_pairs_and_handles_orientation_and_draws(self):
        rows={str(i):{'complete':True,'a':'candidate','b':'champion','scores':[1,1]} for i in range(64)}
        e=paired_evidence(rows,'candidate','champion')
        self.assertEqual(e['games'],128);self.assertEqual(e['score'],1);self.assertLess(e['one_sided_p'],.01)
        reverse=paired_evidence(rows,'champion','candidate');self.assertEqual(reverse['score'],0)
        self.assertEqual(reverse['one_sided_p'],1)
        split={'0':{'complete':True,'a':'candidate','b':'champion','scores':[1,0]}}
        self.assertEqual(paired_evidence(split,'candidate','champion')['one_sided_p'],1)
        split['1']={'complete':False,'a':'candidate','b':'champion','scores':[1,1]}
        self.assertEqual(paired_evidence(split,'candidate','champion')['games'],2)
        split['2']={'complete':True,'a':'candidate','b':'champion','scores':[1,.5]}
        self.assertEqual(paired_evidence(split,'candidate','champion')['positive_pairs'],1)

    def test_champion_requires_minimum_evidence_and_matching_protocol(self):
        from riftlab_stable.champion import publish
        with tempfile.TemporaryDirectory() as folder:
            run=Path(folder);(run/'models').mkdir();(run/'models/iter_0001.pt').write_bytes(b'old')
            (run/'models/iter_0002.pt').write_bytes(b'candidate')
            manifest=publish(run,1,{})
            (run/'config.json').write_text(json.dumps({'provenance':{'test':1}}))
            (run/'elo/sims-16-abc').mkdir(parents=True)
            (run/'elo/active.json').write_text(json.dumps({'pool':'sims-16-abc'}))
            import hashlib
            state={'protocol':{'provenance':{'test':1}},'models':{'iter_0002':{'iteration':2,
                'sha256':hashlib.sha256(b'candidate').hexdigest()}},'matches':{str(i):{
                'complete':True,'a':'iter_0001','b':'iter_0002','scores':[0,0]} for i in range(63)}}
            path=run/'elo/sims-16-abc/state.json';path.write_text(json.dumps(state))
            self.assertEqual(maybe_promote(run,runtime.Settings())['iteration'],1)
            state['matches']['63']={'complete':True,'a':'iter_0001','b':'iter_0002','scores':[0,0]}
            path.write_text(json.dumps(state))
            self.assertEqual(maybe_promote(run,runtime.Settings())['iteration'],2)
            self.assertEqual((run/'models/champion.pt').read_bytes(),b'candidate')
            state['protocol']['provenance']={'test':2};path.write_text(json.dumps(state))
            with self.assertRaisesRegex(ValueError,'another protocol'):maybe_promote(run,runtime.Settings())

    def test_real_continuation_uses_frozen_champion_and_resumes_exact_optimizer_counts(self):
        from riftbound_zero import game
        from riftlab_farm.train import train_run
        from riftlab_stable.migrate import fork_run
        from riftlab_stable.pool import StablePool
        from scripts.evaluate_strength import input_model
        from scripts.track_elo import assert_current_source
        from riftbound_zero.server import ModelStore
        cfg=TrainingConfig(iterations=1,games=2,simulations=2,max_decisions=1600,evaluate_games=0,
            evaluate_previous_games=0,train_steps=2,batch_size=4,hidden=8,blocks=0,time_limit=180)
        game_config={'record_trace':False,'max_turns':200};execution=self.execution()
        settings=runtime.Settings(holdout_games=1,minimum_validation_games=2)
        with tempfile.TemporaryDirectory() as folder:
            source,target=Path(folder)/'source',Path(folder)/'target'
            initial=train_run(source,cfg,engine_module=game,game_config=game_config,workers=2,progress=lambda *a,**k:None)
            _,old=load_checkpoint(source/initial['latest_checkpoint'])
            fork_run(source,target,execution,settings)
            manifest=read_champion(target);self.assertEqual(manifest['iteration'],1)
            fixed_hash=manifest['sha256'];self.assertTrue((target/'stability-ready.json').exists())
            with runtime.activated(execution,settings):
                for iteration in (2,3):
                    runtime.set_context(target,iteration,asdict(cfg),1);cfg.iterations=iteration
                    with StablePool(2,1,execution,settings,target) as pool:
                        result=train_run(target,cfg,pool=pool,game_config=game_config,progress=lambda *a,**k:None)
                    metric=result['metrics'][-1]
                    self.assertEqual(metric['selfplay']['pool']['actor_iteration'],1)
                    self.assertEqual(metric['training']['validation']['retained']['games'],iteration-1)
                    self.assertEqual(metric['training']['validation']['guard_enabled'],iteration==3)
            _,payload=load_checkpoint(target/result['latest_checkpoint'])
            expected_steps=2+sum(m['training']['accepted_steps'] for m in result['metrics'])
            self.assertTrue(all(int(s['step'])==expected_steps for s in payload['optimizer']['state'].values()))
            self.assertEqual(read_champion(target)['sha256'],fixed_hash)
            for i in (1,2,3):
                for row in read_shard(target/f'data/iter_{i:04d}.npz',result['provenance']):
                    self.assertIn(float(row['value'][0]),(0.,.5,1.))
            info=input_model(target/result['latest_checkpoint']);assert_current_source(info)
            evaluator,info=ModelStore(target).get()
            self.assertEqual(info['iteration'],1);self.assertEqual(info['learner_iteration'],3)
            self.assertEqual(checkpoint(target,manifest).name,'iter_0001.pt')
            # Absence of any fresh ladder evidence cannot replace the champion.
            self.assertEqual(maybe_promote(target,settings)['sha256'],fixed_hash)


if __name__=='__main__':unittest.main()
