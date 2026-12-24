"""Prefix selection, policy guard, bank isolation and real branch continuation."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

from riftbound_zero.network import make_network,Evaluator,load_checkpoint
from riftbound_zero.train import episode,TrainingConfig
from riftlab_accel.runtime import execution_settings
from riftlab_accel.training import optimize as raw_optimize
from riftlab_stable.runtime import Settings as BaseSettings
from riftlab_stable.training import smoothed_rows
from riftlab_stable.validation import holdout_seeds,split_replay
from riftlab_adaptive import runtime
from riftlab_adaptive.training import optimize
from riftlab_adaptive.validation import metrics,update_bank,load_bank
import farm_fixture


def measure(value,policy):return {'nll':value,'policy_ce':policy,'joint':value+policy,'games':2}


class AdaptiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):torch.set_num_threads(1)

    def rows(self):return episode(farm_fixture.Game,Evaluator(make_network(hidden=8,blocks=0,seed=3)),seed=12,simulations=2,max_decisions=20)['samples']
    def base(self):return BaseSettings(holdout_games=1,minimum_validation_games=2)
    def settings(self):return runtime.Settings(validation_games=2,minimum_validation_games=2)
    def execution(self):return execution_settings('cpu',max_batch=8,wait_ms=1)

    def selected_run(self,execution):
        rows=self.rows();a=make_network(hidden=8,blocks=0,seed=4);b=copy.deepcopy(a)
        oa=torch.optim.AdamW(a.parameters(),lr=.0001);ob=torch.optim.AdamW(b.parameters(),lr=.0001)
        with runtime.activated(self.execution(),self.base(),self.settings()):
            raw_optimize(a,oa,smoothed_rows(rows,.1),steps=16,batch_size=4,rng=np.random.default_rng(7))
        groups=[{'rows':rows},{'rows':rows}]
        with runtime.activated(execution,self.base(),self.settings()):
            runtime.set_context(Path('.'),1,{},0,{})
            rng=np.random.default_rng(7)
            with patch('riftlab_adaptive.training.split_replay',return_value=([{'rows':rows}],groups)),patch(
                    'riftlab_adaptive.training.update_bank',return_value=groups),patch('riftlab_adaptive.training.metrics',
                    side_effect=[measure(1.,.8),measure(.95,.79),measure(.9,.78),measure(.96,.79),measure(1.1,.8)]):
                result=optimize(b,ob,rows,steps=64,batch_size=4,rng=rng)
        self.assertEqual(result['steps'],64);self.assertEqual(result['accepted_steps'],16)
        self.assertEqual([x['steps'] for x in result['validation']['checked_prefixes']],[8,16,32,64])
        for key,value in a.state_dict().items():torch.testing.assert_close(value,b.state_dict()[key],atol=3e-6,rtol=3e-5)
        for sa,sb in zip(oa.state.values(),ob.state.values()):
            for key in sa:torch.testing.assert_close(sa[key],sb[key],atol=3e-6,rtol=3e-5)
        expected_rng=np.random.default_rng(7)
        for _ in range(64):expected_rng.integers(0,len(rows),size=min(4,len(rows)))
        self.assertEqual(rng.bit_generator.state,expected_rng.bit_generator.state)
        return result

    def test_best_prefix_restores_matching_model_optimizer_and_advances_attempted_rng(self):self.selected_run(self.execution())

    def test_value_improvement_cannot_hide_policy_regression(self):
        rows=self.rows();model=make_network(hidden=8,blocks=0,seed=4);old=copy.deepcopy(model.state_dict())
        optimizer=torch.optim.AdamW(model.parameters(),lr=.0001);groups=[{'rows':rows}]*2
        with runtime.activated(self.execution(),self.base(),self.settings()):
            runtime.set_context(Path('.'),1,{},0,{})
            with patch('riftlab_adaptive.training.split_replay',return_value=(groups,groups)),patch(
                    'riftlab_adaptive.training.update_bank',return_value=groups),patch('riftlab_adaptive.training.metrics',
                    side_effect=[measure(1.,.5),measure(.5,.52),measure(.4,.53)]):
                result=optimize(model,optimizer,rows,steps=16,batch_size=4,rng=np.random.default_rng(5))
        self.assertEqual(result['accepted_steps'],0);self.assertEqual(result['steps'],16)
        self.assertEqual(optimizer.state_dict()['state'],{})
        for key,value in old.items():self.assertTrue(torch.equal(value,model.state_dict()[key]))

    def test_baseline_wins_when_joint_loss_does_not_improve(self):
        rows=self.rows();model=make_network(hidden=8,blocks=0,seed=4);optimizer=torch.optim.AdamW(model.parameters(),lr=.0001)
        groups=[{'rows':rows}]*2
        with runtime.activated(self.execution(),self.base(),self.settings()):
            runtime.set_context(Path('.'),1,{},0,{})
            with patch('riftlab_adaptive.training.split_replay',return_value=(groups,groups)),patch(
                    'riftlab_adaptive.training.update_bank',return_value=groups),patch('riftlab_adaptive.training.metrics',
                    side_effect=[measure(1.,.5),measure(1.005,.499)]):
                result=optimize(model,optimizer,rows,steps=8,batch_size=4,rng=np.random.default_rng(5))
        self.assertEqual(result['accepted_steps'],0)

    def test_bank_keeps_original_reservations_is_bounded_and_detects_tampering(self):
        rows=self.rows();cfg={'games':4,'seed':230};provenance={'test':1};base=self.base()
        with tempfile.TemporaryDirectory() as folder:
            run=Path(folder);(run/'records').mkdir();groups=[]
            for i in (2,3,4):
                seed=next(iter(holdout_seeds(230,i,4,1)))
                group={'seed':seed,'iteration':i,'rows':rows};groups.append(group)
                record={'seed':seed,'status':'completed','trace':[{}]*len(rows)}
                (run/f'records/iter_{i:04d}.jsonl').write_text(json.dumps(record))
            bank=update_bank(run,groups,provenance,1,cfg,base,2)
            self.assertEqual([g['iteration'] for g in bank],[3,4])
            self.assertEqual(len(update_bank(run,groups[-2:],provenance,1,cfg,base,2)),2)
            with self.assertRaisesRegex(ValueError,'origin'):load_bank(run,provenance,2)
            with self.assertRaisesRegex(ValueError,'reserved'):update_bank(run,[{**groups[0],'seed':0}],provenance,1,cfg,base,2)
            manifest=json.loads((run/'validation/bank.json').read_text());data=run/'validation'/manifest['games'][0]['file']
            data.write_bytes(data.read_bytes()+b'tampered')
            with self.assertRaisesRegex(ValueError,'changed'):load_bank(run,provenance,1)

    def test_metrics_use_equal_game_weights_and_legal_policy_targets(self):
        model=make_network(hidden=8,blocks=0,seed=3);rows=self.rows()
        a=metrics(model,[{'rows':rows}]);b=metrics(model,[{'rows':rows*3}])
        for key in ('nll','policy_ce','joint'):self.assertAlmostEqual(a[key],b[key],places=6)
        self.assertAlmostEqual(a['joint'],a['nll']+a['policy_ce'])

    @unittest.skipUnless(importlib.util.find_spec('torch_directml'),'DirectML environment required')
    def test_directml_prefix_selection_matches_cpu_in_a_fresh_process(self):
        if os.environ.get('RIFTLAB_ADAPTIVE_GPU_CHILD')=='1':
            self.selected_run(execution_settings('directml'));return
        import subprocess,sys
        code="""
import os,sys,unittest,torch_directml
torch_directml.device(0)
os.environ['RIFTLAB_ADAPTIVE_GPU_CHILD']='1'
sys.path.insert(0,'tests')
suite=unittest.defaultTestLoader.loadTestsFromName('test_adaptive.AdaptiveTests.test_directml_prefix_selection_matches_cpu_in_a_fresh_process')
raise SystemExit(not unittest.TextTestRunner().run(suite).wasSuccessful())
"""
        result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=90)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_real_migration_preserves_holdouts_and_partial_optimizer_counts_across_resume(self):
        from riftbound_zero import game
        from riftlab_farm.train import train_run
        from riftlab_stable import runtime as legacy_runtime
        from riftlab_stable.migrate import fork_run as stable_fork
        from riftlab_stable.pool import StablePool
        from riftlab_adaptive.migrate import fork_run
        from riftlab_adaptive.pool import AdaptivePool
        from scripts.evaluate_strength import input_model
        from scripts.track_elo import assert_current_source
        from riftbound_zero.server import ModelStore
        from scripts.verify_training import verify
        cfg=TrainingConfig(iterations=1,games=2,simulations=2,max_decisions=1600,evaluate_games=0,
            evaluate_previous_games=0,train_steps=2,batch_size=4,hidden=8,blocks=0,time_limit=180)
        game_config={'record_trace':False,'max_turns':200};base=self.base();settings=self.settings();execution=self.execution()
        with tempfile.TemporaryDirectory() as folder:
            source,stable,target=[Path(folder)/name for name in ('source','stable','adaptive')]
            train_run(source,cfg,engine_module=game,game_config=game_config,workers=2,progress=lambda *a,**k:None)
            stable_fork(source,stable,execution,base)
            with legacy_runtime.activated(execution,base):
                for i in (2,3):
                    legacy_runtime.set_context(stable,i,cfg.identity(),1);cfg.iterations=i
                    with StablePool(2,1,execution,base,stable) as pool:
                        train_run(stable,cfg,pool=pool,game_config=game_config,progress=lambda *a,**k:None)
            _,old=load_checkpoint(stable/'models/iter_0003.pt')
            fork_run(stable,target,execution,settings)
            config=json.loads((target/'config.json').read_text());self.assertEqual(config['initialization']['validation_origin_iteration'],1)
            self.assertEqual(config['initialization']['source_iteration'],3)
            _,copied=load_checkpoint(target/'models/iter_0003.pt')
            self.assertEqual(copied['optimizer']['param_groups'][0]['lr'],.0001)
            for key,state in old['optimizer']['state'].items():
                for name,value in state.items():self.assertTrue(torch.equal(value,copied['optimizer']['state'][key][name]))
            self.assertEqual(old['rng_state']['numpy'],copied['rng_state']['numpy'])
            cfg=TrainingConfig(**config['training'],iterations=4,time_limit=180)
            with runtime.activated(execution,base,settings):
                for i in (4,5):
                    runtime.set_context(target,i,config['training'],1,config['provenance']);cfg.iterations=i
                    with AdaptivePool(2,1,execution,base,settings,target) as pool:
                        result=train_run(target,cfg,pool=pool,game_config=game_config,progress=lambda *a,**k:None)
                    self.assertEqual(result['metrics'][-1]['training']['training_games'],3)
                    self.assertEqual(result['metrics'][-1]['selfplay']['pool']['actor_iteration'],1)
            offset=config['initialization']['optimizer_steps'];kept=sum(m['training']['accepted_steps'] for m in result['metrics'])
            _,payload=load_checkpoint(target/'models/iter_0005.pt')
            self.assertTrue(all(int(x['step'])==offset+kept for x in payload['optimizer']['state'].values()))
            info=input_model(target/'models/iter_0005.pt');assert_current_source(info)
            _,info=ModelStore(target).get();self.assertEqual(info['iteration'],1)
            verify(target)


if __name__=='__main__':unittest.main()
