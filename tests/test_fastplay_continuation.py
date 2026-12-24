"""Real continuation preserves learned state, replay reservations and dispatch."""
import copy
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

import riftbound_zero.train as reference
from riftbound_zero.train import TrainingConfig
from riftlab_accel.runtime import activated as accelerator_activated,execution_settings
from riftlab_accel.training import optimize as raw_optimize
from riftlab_adaptive.runtime import Settings,set_context
from riftlab_adaptive.validation import file_hash
from riftlab_canonical.data import read_shard
from riftlab_canonical.game import Game
from riftlab_canonical.network import make_network,Evaluator,save_checkpoint
from riftlab_canonical.validation import store_game
from riftlab_farm.train import train_run
from riftlab_selection import runtime as selection_runtime
from riftlab_selection.pool import SelectionPool
from riftlab_stable.champion import publish
from riftlab_stable.runtime import Settings as BaseSettings
from riftlab_stable.training import smoothed_rows
from riftlab_stable.validation import holdout_seeds
from scripts.farm_io import atomic_json


class FastplayContinuationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):torch.set_num_threads(1)

    def equal_state(self,left,right):
        if isinstance(left,torch.Tensor):
            self.assertIsInstance(right,torch.Tensor);self.assertEqual(left.dtype,right.dtype)
            self.assertTrue(torch.equal(left,right));return
        if isinstance(left,dict):
            self.assertEqual(left.keys(),right.keys())
            for key in left:self.equal_state(left[key],right[key])
            return
        if isinstance(left,(list,tuple)):
            self.assertEqual(type(left),type(right));self.assertEqual(len(left),len(right))
            for a,b in zip(left,right):self.equal_state(a,b)
            return
        self.assertEqual(left,right)

    def test_pool_aggregates_episode_counters_and_keeps_parent_stats(self):
        from riftlab_fastplay.pool import FastPlayPool
        def parent_collect(pool,jobs,progress=None):
            pool.stats={'workers':2,'cached_games':1,'inference':{'requests':7}}
            yield {'status':'completed','fastplay':{'roots':4,'forced_roots':2,'neural_evaluations':5},'samples':[]}
            yield {'status':'truncated','fastplay':{'roots':2,'forced_roots':1,'neural_evaluations':2},'samples':[]}
            pool.stats['actor_iteration']=359
        pool=FastPlayPool.__new__(FastPlayPool)
        with patch.object(SelectionPool,'collect',parent_collect):
            results=list(pool.collect([]))
        self.assertEqual(len(results),2)
        self.assertEqual(pool.stats,{'workers':2,'cached_games':1,'inference':{'requests':7},
            'actor_iteration':359,'fastplay':{'roots':6,'forced_roots':3,'neural_evaluations':7}})

    def test_full_state_recent_replay_and_real_fast_resume(self):
        from riftlab_fastplay.restart import initialize
        from riftlab_fastplay import runtime
        from riftlab_fastplay.pool import FastPlayPool
        from scripts.checkpoint_io import load_checkpoint,Evaluator as dispatch_evaluator,search
        from scripts.evaluate_strength import input_model,select_opponents
        from scripts.track_elo import assert_current_source
        from scripts.verify_training import verify
        from riftbound_zero.server import ModelStore
        cfg=TrainingConfig(games=2,simulations=2,train_steps=2,batch_size=4,hidden=8,blocks=0,
            evaluate_games=0,evaluate_previous_games=0,max_decisions=1600,learning_rate=.0001,
            seed=1203,replay_iterations=3,temperature_decisions=1600)
        base=BaseSettings(holdout_games=1,minimum_validation_games=2)
        settings=Settings(validation_games=2,minimum_validation_games=2)
        execution=execution_settings('cpu',max_batch=8,wait_ms=1)
        gc={'record_trace':False,'max_turns':200}
        oldp=selection_runtime.provenance_for(None,gc,execution,base,settings)
        model=make_network(hidden=8,blocks=0,seed=14);optimizer=torch.optim.AdamW(model.parameters(),lr=.0001)
        x=np.zeros(10240,np.float32);x[8192:]=-1;x[8193]=1
        warm=[{'x':x,'legal':(1,),'policy':np.asarray([1.],np.float32),'value':np.asarray([1.,0.],np.float32)}]*4
        with accelerator_activated(execution):
            raw_optimize(model,optimizer,smoothed_rows(warm,.1),steps=2,batch_size=4,rng=np.random.default_rng(11))
        with tempfile.TemporaryDirectory() as folder:
            source,target=Path(folder)/'selection',Path(folder)/'fastplay';source.mkdir()
            items=[]
            with selection_runtime.activated(execution,base,settings):
                for i in (358,359):
                    seed=next(iter(holdout_seeds(cfg.seed,i,2,1)))
                    record=reference.episode(Game,Evaluator(model),seed=seed,simulations=2,max_decisions=1600,
                        temperature_decisions=1600,game_config=gc)
                    self.assertEqual(record['status'],'completed')
                    rows=record.pop('samples');items.append(store_game(source,{'seed':seed,'iteration':i,'rows':rows},record,oldp,'bootstrap'))
            atomic_json(source/'canonical-bootstrap.json',{'seeds':[x['seed'] for x in items]})
            initial={'mode':'selection_champion_restart','source_iteration':359,'reference_iteration':359,
                'validation_origin_iteration':359,'optimizer_steps':2,'bootstrap_games':2,
                'bootstrap_sha256':file_hash(source/'canonical-bootstrap.json'),'checkpoint':'fixture-source359'}
            atomic_json(source/'farm-init.json',initial)
            atomic_json(source/'config.json',{'format':'riftbound-zero-reference-run','version':1,
                'training':cfg.identity(),'provenance':oldp,'initialization':initial})
            atomic_json(source/'validation/bank.json',{'version':2,'origin':359,'provenance':oldp,'games':items,'seen':[i['seed'] for i in items]})
            rng={'python':random.Random(1203).getstate(),'numpy':np.random.default_rng(1203).bit_generator.state,
                'torch':torch.Generator().manual_seed(1203).get_state()}
            save_checkpoint(source/'models/iter_0359.pt',model,provenance=oldp,iteration=359,optimizer=optimizer,rng_state=rng)
            publish(source,359,{'kind':'fixture champion'})
            for i in (360,361,362):
                current=TrainingConfig(**cfg.identity(),iterations=i,time_limit=180)
                with selection_runtime.activated(execution,base,settings):
                    set_context(source,i,cfg.identity(),359,oldp)
                    with SelectionPool(2,1,execution,base,settings,source) as pool:
                        old_summary=train_run(source,current,pool=pool,engine_module='riftlab_canonical.game',game_config=gc,progress=lambda *a,**k:None)
                self.assertEqual(old_summary['latest_iteration'],i)
            original,payload=load_checkpoint(source/'models/iter_0362.pt',provenance=oldp)
            self.assertIn('metrics',payload['extra'])
            source_manifest=json.loads((source/'validation/bank.json').read_text(encoding='utf-8'))
            report=initialize(source,target,execution,base,settings)
            config=json.loads((target/'config.json').read_text(encoding='utf-8'));p=config['provenance'];init=config['initialization']
            copied,transferred=load_checkpoint(target/'models/iter_0362.pt',provenance=p)
            self.equal_state(original.state_dict(),copied.state_dict())
            self.equal_state(payload['optimizer'],transferred['optimizer'])
            self.equal_state(payload['rng_state'],transferred['rng_state'])
            self.assertNotIn('metrics',transferred['extra'])
            self.assertEqual(config['training'],cfg.identity())
            self.assertEqual(init['source_iteration'],362);self.assertEqual(init['reference_iteration'],359)
            self.assertEqual(init['validation_origin_iteration'],359)
            self.assertEqual(init['replay_iterations'],[360,361,362])
            self.assertEqual(init['optimizer_steps'],int(next(iter(payload['optimizer']['state'].values()))['step']))
            self.assertEqual(len(report['replay_audit']),3)
            self.assertEqual(init['replay_positions'],sum(len(read_shard(source/f'data/iter_{i:04d}.npz',oldp)) for i in (360,361,362)))
            for i in (360,361,362):
                a,b=read_shard(source/f'data/iter_{i:04d}.npz',oldp),read_shard(target/f'data/iter_{i:04d}.npz',p)
                self.assertEqual(len(a),len(b))
                for left,right in zip(a,b):
                    self.assertEqual(left['legal'],right['legal']);self.assertEqual(left['player'],right['player'])
                    for key in ('x','policy','value'):np.testing.assert_array_equal(left[key],right[key])
            target_manifest=json.loads((target/'validation/bank.json').read_text(encoding='utf-8'))
            self.assertEqual(target_manifest['origin'],359)
            self.assertEqual(target_manifest['seen'],source_manifest['seen'])
            self.assertTrue(all(x['kind']=='bootstrap' for x in target_manifest['games']))
            _,champion=load_checkpoint(target/'models/iter_0359.pt',provenance=p)
            _,old_champion=load_checkpoint(source/'models/iter_0359.pt',provenance=oldp)
            self.equal_state(champion['state_dict'],old_champion['state_dict'])
            info=input_model(target/'models/iter_0362.pt');assert_current_source(info)
            opponents=select_opponents(target,json.loads((target/'summary.json').read_text(encoding='utf-8')),362)
            self.assertEqual(opponents['Farm starting weights']['iteration'],359)
            evaluator,meta=ModelStore(target).get();self.assertEqual(meta['iteration'],359)
            forced=Game(3,gc);forced.prompt(1,'priority',[(0,'Pass priority',{'type':'pass'})])
            expected=dispatch_evaluator(copied)(forced.encode(1),forced.legal())[1]
            analysis=search(forced,dispatch_evaluator(copied),simulations=2)
            self.assertEqual(analysis.simulations,0)
            np.testing.assert_allclose(analysis.win,[expected[1],expected[0]],atol=1e-7)
            for i in (363,364):
                current=TrainingConfig(**cfg.identity(),iterations=i,time_limit=180)
                old_episode=reference.episode
                with runtime.activated(execution,base,settings):
                    set_context(target,i,cfg.identity(),359,p)
                    with FastPlayPool(2,1,execution,base,settings,target) as pool:
                        result=train_run(target,current,pool=pool,engine_module='riftlab_canonical.game',game_config=gc,progress=lambda *a,**k:None)
                self.assertIs(reference.episode,old_episode)
                self.assertEqual(result['latest_iteration'],i)
                self.assertEqual([m['iteration'] for m in result['metrics']],list(range(363,i+1)))
                # Three shards = six games; exactly three remain training-only.
                self.assertEqual(result['metrics'][-1]['training']['training_games'],3)
                self.assertEqual(result['metrics'][-1]['selfplay']['pool']['actor_iteration'],359)
                records=[json.loads(x) for x in (target/f'records/iter_{i:04d}.jsonl').read_text(encoding='utf-8').splitlines()]
                self.assertTrue(all(r['status']=='completed' and r['fastplay']['forced_roots']>0 for r in records))
                self.assertTrue(all(r['fastplay']['performed_simulations']<r['fastplay']['requested_simulations'] for r in records))
            _,final=load_checkpoint(target/'models/iter_0364.pt',provenance=p)
            steps=init['optimizer_steps']+sum(m['training']['accepted_steps'] for m in result['metrics'])
            self.assertTrue(all(int(x['step'])==steps for x in final['optimizer']['state'].values()))
            info=input_model(target/'models/iter_0364.pt');assert_current_source(info)
            verify(target)


if __name__=='__main__':unittest.main()
