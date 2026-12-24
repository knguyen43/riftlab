"""Aligned prefix selection, hard safety guards and exact optimizer rollback."""
import copy
import math
import json
from pathlib import Path
import random
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import torch

from riftbound_zero.network import make_network
from riftlab_accel.runtime import activated, execution_settings
from riftlab_accel.training import optimize as raw_optimize
from riftlab_canonical.network import CanonicalNet
from riftlab_stable.training import smoothed_rows
from riftlab_selection import training


def measure(nll=1., policy=.8, smoothed=.9):
    return {'nll':nll, 'policy_ce':policy, 'smoothed_nll':smoothed,
            'joint':nll+policy, 'selection_joint':smoothed+policy,
            'games':2, 'positions':12, 'brier':.2}


class KnownPredictions(torch.nn.Module):
    def forward(self, x, players):
        return x[:,2:5], x[:,:2], torch.zeros((len(x),2))


class SelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def rows(self):
        rows=[]
        for i in range(6):
            x=np.zeros(10240,np.float32);x[8192:]=-1
            legal=(1,100,101)
            x[8192+np.asarray(legal)]=legal
            x[i]=.1+i*.03
            rows.append({'x':x, 'legal':legal,
                         'policy':np.asarray([.2,.5,.3],np.float32),
                         'value':np.asarray([i%2,1-i%2],np.float32)})
        return rows

    def model(self):
        return CanonicalNet(make_network(hidden=8,blocks=0,seed=14))

    def execution(self):
        return execution_settings('cpu',max_batch=8,wait_ms=1)

    def context(self):
        return SimpleNamespace(
            BASE=SimpleNamespace(holdout_games=1,value_smoothing=.1),
            SETTINGS=SimpleNamespace(chunk_steps=8,validation_games=2,
                minimum_validation_games=2,value_tolerance=.02,
                policy_tolerance=.01,minimum_joint_improvement=1e-6,
                prefixes=(1,2,4,8,16,32,64)),
            CONTEXT={'run':Path('.'),'iteration':1,'training':{},
                     'source_iteration':0,'provenance':{}})

    def run_selection(self, model, optimizer, rows, metrics, *, steps=64, seed=7):
        groups=[{'rows':rows}]*2;rng=np.random.default_rng(seed)
        with activated(self.execution()), patch.object(training,'runtime',self.context()), patch.object(
                training,'split_replay',return_value=([{'rows':rows}],groups)), patch.object(
                training,'update_bank',return_value=groups), patch.object(training,'metrics',side_effect=metrics):
            result=training.optimize(model,optimizer,rows,steps=steps,batch_size=4,rng=rng)
        return result,rng

    def test_smoothed_score_and_hard_metrics_use_exact_labels_and_legal_mask(self):
        x=np.asarray([math.log(.8),math.log(.2),math.log(.25),1000.,math.log(.75)],np.float32)
        row={'x':x,'value':np.asarray([1.,0.],np.float32),
             'legal':(0,2),'policy':np.asarray([.4,.6],np.float32)}
        old=copy.deepcopy(row)
        m=training.metrics(KnownPredictions(),[{'rows':[row]}],epsilon=.1)
        expected_hard=-math.log(.8)
        expected_soft=-.95*math.log(.8)-.05*math.log(.2)
        expected_policy=-.4*math.log(.25)-.6*math.log(.75)
        self.assertAlmostEqual(m['nll'],expected_hard,places=6)
        self.assertAlmostEqual(m['smoothed_nll'],expected_soft,places=6)
        self.assertAlmostEqual(m['policy_ce'],expected_policy,places=6)
        self.assertAlmostEqual(m['brier'],.04,places=6)
        self.assertAlmostEqual(m['joint'],expected_hard+expected_policy,places=6)
        self.assertAlmostEqual(m['selection_joint'],expected_soft+expected_policy,places=6)
        zero=training.metrics(KnownPredictions(),[{'rows':[row]}],epsilon=0.)
        self.assertAlmostEqual(zero['smoothed_nll'],zero['nll'],places=7)
        self.assertAlmostEqual(zero['selection_joint'],zero['joint'],places=7)
        for key in ('x','value','policy'):np.testing.assert_array_equal(row[key],old[key])

    def test_metrics_weight_games_equally_despite_different_lengths(self):
        def row(p):
            return {'x':np.asarray([math.log(p),math.log(1-p),0.,99.,0.],np.float32),
                    'value':np.asarray([1.,0.],np.float32),'legal':(0,2),
                    'policy':np.asarray([.5,.5],np.float32)}
        a,b=row(.8),row(.2)
        first=training.metrics(KnownPredictions(),[{'rows':[a]},{'rows':[b]}],epsilon=.1)
        repeated=training.metrics(KnownPredictions(),[{'rows':[a]*5},{'rows':[b]}],epsilon=.1)
        self.assertEqual(repeated['positions'],6)
        for key in ('nll','smoothed_nll','policy_ce','joint','selection_joint','brier'):
            self.assertAlmostEqual(first[key],repeated[key],places=7)
        self.assertAlmostEqual(first['nll'],(-math.log(.8)-math.log(.2))/2,places=6)

    def test_short_prefix_restores_matching_weights_adam_and_consumes_all_attempted_rng(self):
        rows=self.rows();expected=self.model();actual=copy.deepcopy(expected)
        eo=torch.optim.AdamW(expected.parameters(),lr=.0001)
        ao=torch.optim.AdamW(actual.parameters(),lr=.0001)
        with activated(self.execution()):
            raw_optimize(expected,eo,smoothed_rows(rows,.1),steps=2,batch_size=4,rng=np.random.default_rng(7))
        trajectory=[measure(),measure(.999,.799,.88),measure(1.005,.798,.82),
                    measure(1.007,.799,.84),measure(1.008,.8,.85),
                    measure(1.009,.8,.86),measure(1.01,.8,.87),measure(1.011,.8,.88)]
        result,rng=self.run_selection(actual,ao,rows,trajectory)
        self.assertEqual(result['accepted_steps'],2)
        self.assertEqual(result['steps'],64)
        self.assertEqual([x['steps'] for x in result['validation']['checked_prefixes']],[1,2,4,8,16,32,64])
        # Hard joint got worse at step 2; the aligned objective is better.
        self.assertGreater(result['validation']['retained']['joint'],result['validation']['before']['joint'])
        for key,value in expected.state_dict().items():
            torch.testing.assert_close(value,actual.state_dict()[key],atol=1e-7,rtol=1e-6)
        for left,right in zip(eo.state.values(),ao.state.values()):
            for key in left:torch.testing.assert_close(left[key],right[key],atol=1e-7,rtol=1e-6)
        self.assertTrue(all(int(state['step'])==2 for state in ao.state.values()))
        consumed=np.random.default_rng(7)
        for _ in range(64):consumed.integers(0,len(rows),size=4)
        self.assertEqual(rng.bit_generator.state,consumed.bit_generator.state)

    def test_baseline_rollback_preserves_existing_adam_state(self):
        rows=self.rows();model=self.model();optimizer=torch.optim.AdamW(model.parameters(),lr=.0001)
        with activated(self.execution()):
            raw_optimize(model,optimizer,smoothed_rows(rows,.1),steps=3,batch_size=4,rng=np.random.default_rng(12))
        old_weights=copy.deepcopy(model.state_dict());old_optimizer=copy.deepcopy(optimizer.state_dict())
        result,_=self.run_selection(model,optimizer,rows,[measure(),measure(1.001,.801,.901)],steps=1)
        self.assertEqual(result['accepted_steps'],0)
        for key,value in old_weights.items():self.assertTrue(torch.equal(value,model.state_dict()[key]))
        for key,state in old_optimizer['state'].items():
            for field,value in state.items():self.assertTrue(torch.equal(value,optimizer.state_dict()['state'][key][field]))

    def test_hard_value_guard_rejects_improved_soft_objective(self):
        rows=self.rows();model=self.model();optimizer=torch.optim.AdamW(model.parameters(),lr=.0001)
        result,_=self.run_selection(model,optimizer,rows,[measure(),measure(1.021,.79,.5)],steps=1)
        self.assertEqual(result['accepted_steps'],0)
        self.assertFalse(result['validation']['checked_prefixes'][0]['eligible'])
        self.assertEqual(optimizer.state_dict()['state'],{})

    def test_policy_guard_rejects_improved_soft_value(self):
        rows=self.rows();model=self.model();optimizer=torch.optim.AdamW(model.parameters(),lr=.0001)
        result,_=self.run_selection(model,optimizer,rows,[measure(),measure(.99,.811,.5)],steps=1)
        self.assertEqual(result['accepted_steps'],0)
        self.assertFalse(result['validation']['checked_prefixes'][0]['eligible'])
        self.assertEqual(optimizer.state_dict()['state'],{})

    def test_nonpower_of_two_budget_is_checked_and_not_exceeded(self):
        rows=self.rows();model=self.model();optimizer=torch.optim.AdamW(model.parameters(),lr=.0001)
        result,_=self.run_selection(model,optimizer,rows,[measure(),measure(.999,.799,.89),
            measure(.998,.798,.88),measure(.997,.797,.87)],steps=3)
        self.assertEqual(result['steps'],3)
        self.assertEqual(result['accepted_steps'],3)
        self.assertEqual([x['steps'] for x in result['validation']['checked_prefixes']],[1,2,3])
        self.assertTrue(all(int(state['step'])==3 for state in optimizer.state.values()))

    def test_champion_restart_preserves_optimizer_and_resumes_real_games(self):
        from riftbound_zero import game as game_module
        from riftbound_zero.train import TrainingConfig, episode
        from riftlab_adaptive.runtime import Settings, set_context
        from riftlab_stable.runtime import Settings as BaseSettings
        from riftlab_stable.validation import holdout_seeds
        from riftlab_canonical.game import Game
        from riftlab_canonical.network import Evaluator, save_checkpoint, load_checkpoint
        from riftlab_canonical.runtime import activated as canonical_activated, provenance_for
        from riftlab_canonical.validation import store_game
        from riftlab_selection import runtime
        from riftlab_selection.restart import initialize
        from riftlab_selection.pool import SelectionPool
        from riftlab_farm.train import train_run
        from scripts.farm_io import atomic_json
        from scripts.evaluate_strength import input_model
        from scripts.track_elo import assert_current_source
        from scripts.verify_training import verify
        from riftbound_zero.server import ModelStore
        cfg=TrainingConfig(games=2,simulations=2,train_steps=3,batch_size=4,
            hidden=8,blocks=0,max_decisions=1600,evaluate_games=0,evaluate_previous_games=0,
            seed=731,learning_rate=.0001)
        base=BaseSettings(holdout_games=1,minimum_validation_games=2)
        settings=Settings(validation_games=2,minimum_validation_games=2)
        execution=self.execution();gc={'record_trace':False,'max_turns':200}
        oldp=provenance_for(game_module,gc,execution,base,settings)
        core=self.model();optimizer=torch.optim.AdamW(core.parameters(),lr=.0001)
        with activated(execution):
            raw_optimize(core,optimizer,smoothed_rows(self.rows(),.1),steps=2,batch_size=4,rng=np.random.default_rng(18))
        with tempfile.TemporaryDirectory() as folder:
            source,target=Path(folder)/'canonical',Path(folder)/'selection';source.mkdir()
            atomic_json(source/'config.json',{'format':'riftbound-zero-reference-run','version':1,
                'training':cfg.identity(),'provenance':oldp,
                'initialization':{'source_iteration':358,'validation_origin_iteration':358}})
            rng={'python':random.Random(731).getstate(),'numpy':np.random.default_rng(731).bit_generator.state,
                 'torch':torch.Generator().manual_seed(731).get_state()}
            save_checkpoint(source/'models/iter_0359.pt',core,provenance=oldp,iteration=359,optimizer=optimizer,rng_state=rng)
            items=[]
            with canonical_activated(execution,base,settings):
                for i in (359,360):
                    seed=next(iter(holdout_seeds(731,i,2,1)))
                    record=episode(Game,Evaluator(core),seed=seed,simulations=2,max_decisions=1600,game_config=gc)
                    self.assertEqual(record['status'],'completed')
                    rows=record.pop('samples');group={'seed':seed,'iteration':i,'rows':rows}
                    items.append(store_game(source,group,record,oldp,'selfplay'))
            atomic_json(source/'validation/bank.json',{'version':2,'origin':358,'provenance':oldp,
                'games':items,'seen':[x['seed'] for x in items]})
            initialize(source,target,execution,base,settings)
            config=json.loads((target/'config.json').read_text(encoding='utf-8'))
            copied,payload=load_checkpoint(target/'models/iter_0359.pt',provenance=config['provenance'])
            self.assertEqual(config['initialization']['source_iteration'],359)
            self.assertEqual(config['initialization']['optimizer_steps'],2)
            self.assertEqual(config['initialization']['mode'],'selection_champion_restart')
            self.assertIn('selection',config['provenance'])
            self.assertNotEqual(config['training']['seed'],731)
            self.assertFalse((target/'data').exists())
            for name,value in core.state_dict().items():self.assertTrue(torch.equal(value,copied.state_dict()[name]))
            old=optimizer.state_dict()
            for key,state in old['state'].items():
                for field,value in state.items():self.assertTrue(torch.equal(value,payload['optimizer']['state'][key][field]))
            cfg=TrainingConfig(**config['training'],iterations=360,time_limit=180)
            for i in (360,361):
                cfg.iterations=i
                with runtime.activated(execution,base,settings):
                    set_context(target,i,config['training'],359,config['provenance'])
                    with SelectionPool(2,1,execution,base,settings,target) as pool:
                        result=train_run(target,cfg,pool=pool,engine_module='riftlab_canonical.game',game_config=gc,progress=lambda *a,**k:None)
                self.assertEqual(result['latest_iteration'],i)
                self.assertEqual(result['metrics'][-1]['selfplay']['pool']['actor_iteration'],359)
                self.assertIn('selection_joint',result['metrics'][-1]['training']['validation']['before'])
            _,final=load_checkpoint(target/'models/iter_0361.pt')
            kept=sum(m['training']['accepted_steps'] for m in result['metrics'])
            self.assertTrue(all(int(x['step'])==2+kept for x in final['optimizer']['state'].values()))
            info=input_model(target/'models/iter_0361.pt');assert_current_source(info)
            _,info=ModelStore(target).get();self.assertEqual(info['iteration'],359)
            verify(target)


if __name__=='__main__':unittest.main()
