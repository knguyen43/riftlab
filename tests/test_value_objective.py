"""Hard-value configuration, exact continuation and unchanged playing evidence."""
import copy
from dataclasses import asdict
import json
from pathlib import Path
import random
import tempfile
import unittest

import numpy as np
import torch

from scripts.farm_io import atomic_json
from scripts.elo_ladder import Ladder, file_sha
from scripts.evaluate_strength import input_model
from scripts.value_objective import hard_provenance, initialize, reseal_shard
from riftbound_zero.train import TrainingConfig
from riftlab_accel.runtime import execution_settings
from riftlab_adaptive.runtime import Settings
from riftlab_canonical.data import write_shard, read_shard
from riftlab_canonical.game import Game
from riftlab_canonical.network import make_network, save_checkpoint, load_checkpoint
from riftlab_canonical.validation import store_game
from riftlab_fastplay.runtime import provenance_for
from riftlab_selection.training import metrics
from riftlab_stable.champion import publish, read_champion
from riftlab_stable.runtime import Settings as BaseSettings
from riftlab_stable.validation import holdout_seeds


def equal_tree(test, left, right):
    if isinstance(left, torch.Tensor):
        test.assertTrue(torch.equal(left, right))
    elif isinstance(left, dict):
        test.assertEqual(left.keys(), right.keys())
        for key in left: equal_tree(test, left[key], right[key])
    elif isinstance(left, (tuple,list)):
        test.assertEqual(len(left),len(right))
        for a,b in zip(left,right): equal_tree(test,a,b)
    else:
        test.assertEqual(left,right)


class ValueObjectiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): torch.set_num_threads(1)

    def config(self):
        cfg=TrainingConfig(games=2,simulations=2,evaluate_games=0,evaluate_previous_games=0,
            train_steps=2,batch_size=4,hidden=8,blocks=0,replay_iterations=1,seed=731,temperature_decisions=1600)
        base=BaseSettings(holdout_games=1)
        settings=Settings(validation_games=2,minimum_validation_games=1)
        p=provenance_for(None,{'record_trace':False,'max_turns':200},execution_settings('cpu'),base,settings)
        return {'training':cfg.identity(),'provenance':p}

    def game(self, seed, config):
        game=Game(seed,config);rng=np.random.default_rng(seed);rows=[];trace=[]
        for _ in range(1600):
            if game.over: break
            legal=game.legal();player=game.to_move
            rows.append({'x':game.encode(player),'player':player,'legal':tuple(legal),
                'policy':np.full(len(legal),1/len(legal),np.float32)})
            action=int(rng.choice(legal));chance=list(game.step(action))
            trace.append({'player':player,'action':action,'chance':chance})
        self.assertTrue(game.over);self.assertFalse(game.aborted)
        outcome=game.result()
        for row in rows: row['value']=np.asarray([outcome[row['player']],outcome[1-row['player']]],np.float32)
        return rows,{'seed':seed,'status':'completed','trace':trace,'outcome':outcome,
            'decisions':len(trace),'termination_reason':game.termination_reason}

    def test_only_value_smoothing_changes_and_zero_selection_matches_hard_loss(self):
        config=self.config();old=copy.deepcopy(config);p,base,_=hard_provenance(config)
        expected=copy.deepcopy(config['provenance']);expected['stability']['settings']['value_smoothing']=0.
        self.assertEqual(p,expected);self.assertEqual(config,old);self.assertEqual(base.value_smoothing,0.)
        model=make_network(hidden=8,blocks=0,seed=4);rows,_=self.game(2_000_731,p['game_config'])
        measured=metrics(model,[{'rows':rows[:12]}],base.value_smoothing)
        self.assertEqual(measured['nll'],measured['smoothed_nll'])
        self.assertEqual(measured['joint'],measured['selection_joint'])
        with self.assertRaises(ValueError): hard_provenance({'provenance':p})

    def test_resealing_changes_no_target_or_feature_arrays_and_rejects_wrong_source(self):
        config=self.config();p,_,_=hard_provenance(config);rows,_=self.game(2_000_731,p['game_config'])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'data.npz';write_shard(path,rows[:5],config['provenance'])
            with np.load(path,allow_pickle=False) as a: before={k:a[k] for k in a.files}
            reseal_shard(path,config['provenance'],p)
            with np.load(path,allow_pickle=False) as a:
                for key in before:
                    if key!='provenance': np.testing.assert_array_equal(before[key],a[key])
            unchanged=file_sha(path)
            with self.assertRaises(ValueError): reseal_shard(path,config['provenance'],p)
            self.assertEqual(file_sha(path),unchanged)

    def test_fork_preserves_learner_adam_rng_reservations_history_champion_and_elo(self,
            initialize_fn=None,source_smoothing=.1,expected_exploration=True):
        initialize_fn=initialize_fn or initialize
        config=self.config();old=config['provenance'];cfg=config['training']
        old['stability']['settings']['value_smoothing']=source_smoothing
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'old';target=Path(folder)/'new';source.mkdir()
            rows=[];games=[];groups=[]
            for seed in [cfg['seed']+2_000_000+i for i in range(2)]:
                samples,record=self.game(seed,old['game_config']);rows.extend(samples);games.append(record)
                groups.append({'seed':seed,'iteration':2,'rows':samples})
            (source/'records').mkdir();(source/'records/iter_0002.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in games))
            write_shard(source/'data/iter_0002.npz',rows,old)
            reserved=next(iter(holdout_seeds(cfg['seed'],2,2,1)));index=next(i for i,g in enumerate(groups) if g['seed']==reserved)
            item=store_game(source,groups[index],games[index],old,'bootstrap')
            atomic_json(source/'canonical-bootstrap.json',{'seeds':[reserved]})
            atomic_json(source/'validation/bank.json',{'version':2,'origin':1,'provenance':old,'games':[item],'seen':[reserved]})
            init={'source_iteration':1,'reference_iteration':1,'validation_origin_iteration':1,'optimizer_steps':1,
                'bootstrap_sha256':file_sha(source/'canonical-bootstrap.json'),
                'evaluation_mix':{'training':{'random_games':2,'previous_games':8},'elo':{'random_pairs':8,'network_pairs':80,'network_first':True}}}
            config.update(format='riftbound-zero-reference-run',version=1,initialization=init)
            metric={'iteration':2,'training':{'accepted_steps':0,'steps':2,'value_smoothing':source_smoothing}}
            atomic_json(source/'config.json',config);atomic_json(source/'farm-init.json',init)
            atomic_json(source/'summary.json',{'status':'complete','latest_iteration':2,'metrics':[metric],
                'provenance':old,'initialization':init,'latest_checkpoint':'models/iter_0002.pt'})
            (source/'metrics.jsonl').write_text(json.dumps(metric)+'\n')
            model=make_network(hidden=8,blocks=0,seed=4);optimizer=torch.optim.AdamW(model.parameters(),lr=cfg['learning_rate'],weight_decay=1e-4)
            # Real nonempty Adam state makes a weights-only restart fail this test.
            optimizer.zero_grad();sum(v.square().sum() for v in model.parameters()).backward();optimizer.step()
            rng={'python':random.Random(4).getstate(),'numpy':np.random.default_rng(4).bit_generator.state,'torch':torch.get_rng_state()}
            for i in (1,2):save_checkpoint(source/f'models/iter_{i:04d}.pt',model,provenance=old,iteration=i,optimizer=optimizer,rng_state=rng)
            publish(source,1,{'kind':'fixture'})
            candidate=input_model(source/'models/iter_0002.pt');opponent=input_model(source/'models/iter_0001.pt')
            ladder=Ladder(source,candidate);ladder.register(opponent)
            pair={'seed':games[0]['seed'],'pair':0,'opponent':'random','games':[{**copy.deepcopy(games[0]),'network_seat':s} for s in (0,1)]}
            ladder.add_pair(pair,candidate,None);ladder.add_pair({**pair,'opponent':'iter_0001'},candidate,opponent)
            ladder.state['last_evaluated_iteration']=2;ladder.publish()
            before={str(p.relative_to(source)):file_sha(p) for p in source.rglob('*') if p.is_file() and p.name!='.train.lock'}
            report=initialize_fn(source,target)
            new=json.loads((target/'config.json').read_text())
            self.assertEqual(new['training'],cfg);self.assertEqual(new['provenance']['stability']['settings']['value_smoothing'],0.)
            self.assertEqual((target/'metrics.jsonl').read_bytes(),(source/'metrics.jsonl').read_bytes())
            for i in (1,2):
                _,a=load_checkpoint(source/f'models/iter_{i:04d}.pt');_,b=load_checkpoint(target/f'models/iter_{i:04d}.pt',provenance=new['provenance'])
                for key in ('state_dict','optimizer','rng_state'): equal_tree(self,a[key],b[key])
            self.assertEqual(read_champion(target)['iteration'],1)
            self.assertEqual(new['initialization']['optimizer_steps'],1);self.assertEqual(new['initialization']['inherited_optimizer_steps'],1)
            self.assertEqual(new['initialization']['validation_origin_iteration'],1)
            transferred=read_shard(target/'data/iter_0002.npz',new['provenance'])
            for a,b in zip(rows,transferred):
                for key in ('x','policy','value'):np.testing.assert_array_equal(a[key],b[key])
            active=json.loads((target/'elo/active.json').read_text());state=json.loads((target/'elo'/active['pool']/'state.json').read_text())
            self.assertEqual(state['matches'],ladder.state['matches']);self.assertIsNone(state['pending_batch'])
            for info in state['models'].values():self.assertTrue(Path(info['path']).is_relative_to(target))
            self.assertEqual(report['elo']['recorded_pairs'],2);self.assertEqual(report['exploration_unchanged'],expected_exploration)
            for path,digest in before.items():self.assertEqual(file_sha(source/path),digest)
            with self.assertRaises(ValueError):initialize_fn(source,target)


if __name__=='__main__':unittest.main()
