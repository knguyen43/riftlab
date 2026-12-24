"""Device-independent parity, real batched IPC, failure routing and optimizer state."""
import copy
import importlib
import queue
from pathlib import Path
import tempfile
import unittest

import numpy as np
import torch

from riftbound_zero.network import make_network, Evaluator, load_checkpoint
from riftbound_zero.train import TrainingConfig, episode, optimize as reference_optimize
from riftlab_accel import runtime
from riftlab_accel.inference import BatchNetwork, InferenceService, InferenceClient
from riftlab_accel.pool import BatchedPool
from riftlab_accel.training import optimize, move_model_optimizer, directml_adamw_step

fixture = importlib.import_module("farm_fixture")


class AccelerationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def settings(self):
        return runtime.execution_settings("cpu", max_batch=8, wait_ms=2)

    def test_batched_predictions_preserve_per_row_legal_masks_and_reference_values(self):
        model = make_network(hidden=16, blocks=1, seed=15)
        rng = np.random.default_rng(100)
        requests = [(rng.normal(size=8192).astype(np.float32), legal, 2) for legal in ([1,3,7], [], [12], [0,2047])]
        actual = BatchNetwork(model)(requests)
        for request, result in zip(requests, actual):
            expected = Evaluator(model)(*request)
            for a,b in zip(result, expected):
                np.testing.assert_allclose(a,b,atol=2e-6,rtol=2e-5)
        for bad in ((np.zeros(4),[1],2),(np.zeros(8192),[1,1],2),(np.zeros(8192),[1],3)):
            with self.assertRaises(ValueError): BatchNetwork(model)([bad])

    def test_accelerated_objective_and_adamw_updates_match_reference_on_cpu(self):
        a = make_network(hidden=16, blocks=1, seed=9); b = copy.deepcopy(a)
        rows = episode(fixture.Game, Evaluator(a), seed=123, simulations=4, max_decisions=20)["samples"]
        oa = torch.optim.AdamW(a.parameters(),lr=.001,weight_decay=1e-4)
        ob = torch.optim.AdamW(b.parameters(),lr=.001,weight_decay=1e-4)
        expected = reference_optimize(a,oa,rows,steps=3,batch_size=4,rng=np.random.default_rng(19))
        with runtime.activated(self.settings()):
            actual = optimize(b,ob,rows,steps=3,batch_size=4,rng=np.random.default_rng(19))
        self.assertAlmostEqual(actual["total_loss"],expected["total_loss"],places=6)
        for key,value in a.state_dict().items():
            torch.testing.assert_close(value,b.state_dict()[key],atol=2e-6,rtol=2e-5)
        self.assertTrue(all(p.device.type=="cpu" for p in b.parameters()))
        self.assertTrue(all(int(s["step"])==3 for s in ob.state.values()))

    def test_inference_service_refuses_stale_weights_without_hanging_clients(self):
        import threading
        requests, replies, stop = queue.Queue(), [queue.Queue()], threading.Event()
        service = InferenceService(requests,replies,stop,self.settings())
        try:
            service.set_model(make_network(hidden=8,blocks=0),"new")
            client = InferenceClient(requests,replies[0],stop,0,"old",2)
            with self.assertRaisesRegex(RuntimeError,"Stale inference generation"):
                client(np.zeros(8192,np.float32),[0,1])
            self.assertTrue(stop.is_set())
        finally: service.close()

    def test_device_moves_rebind_optimizer_when_the_backend_replaces_parameters(self):
        class ReplacingLinear(torch.nn.Linear):
            def to(self,device):
                self.weight=torch.nn.Parameter(self.weight.detach().clone())
                self.bias=torch.nn.Parameter(self.bias.detach().clone())
                return self
        model=ReplacingLinear(2,1)
        optimizer=torch.optim.AdamW(model.parameters(),lr=.01)
        model(torch.ones(1,2)).sum().backward();optimizer.step();optimizer.zero_grad(set_to_none=True)
        previous=list(model.parameters())
        move_model_optimizer(model,optimizer,'cpu')
        self.assertTrue(all(a is not b for a,b in zip(previous,model.parameters())))
        self.assertTrue(all(a is b for a,b in zip(optimizer.param_groups[0]['params'],model.parameters())))
        self.assertTrue(all(int(optimizer.state[p]['step'])==1 for p in model.parameters()))
        before=model.weight.detach().clone()
        model(torch.ones(1,2)).sum().backward();optimizer.step()
        self.assertFalse(torch.equal(before,model.weight))

    def test_directml_adamw_algebra_preserves_reference_state_and_resume(self):
        a=torch.nn.Linear(7,3);b=copy.deepcopy(a)
        oa=torch.optim.AdamW(a.parameters(),lr=.001,foreach=False)
        ob=torch.optim.AdamW(b.parameters(),lr=.001,foreach=False)
        generator=torch.Generator().manual_seed(17)
        for _ in range(5):
            x=torch.randn(11,7,generator=generator)
            for model,opt in ((a,oa),(b,ob)):
                opt.zero_grad();model(x).square().mean().backward()
            oa.step();directml_adamw_step(ob)
        for av,bv in zip(a.parameters(),b.parameters()):torch.testing.assert_close(av,bv,atol=1e-7,rtol=1e-6)
        for sa,sb in zip(oa.state.values(),ob.state.values()):
            for key in sa:torch.testing.assert_close(sa[key],sb[key],atol=1e-7,rtol=1e-6)

    def test_spawn_workers_use_shared_batches_replay_and_resume_cached_results(self):
        cfg=TrainingConfig(games=4,simulations=4,max_decisions=20,hidden=8,blocks=0)
        model=make_network(hidden=8,blocks=0,seed=cfg.seed)
        with tempfile.TemporaryDirectory() as folder, runtime.activated(self.settings()):
            provenance=runtime.provenance_for(fixture,{})
            with BatchedPool(4,1,self.settings()) as pool:
                jobs=pool.jobs(folder,model,cfg,fixture.__name__,{},provenance,1,None)
                records=list(pool.collect(jobs))
                self.assertEqual(len(records),4)
                self.assertGreater(pool.stats["inference"]["requests"],0)
                self.assertGreater(pool.stats["inference"]["max_batch"],1)
                for i,result in enumerate(records):
                    self.assertEqual(result["status"],"completed")
                    reference=episode(fixture.Game,Evaluator(model),seed=jobs[i]["seed"],simulations=cfg.simulations,
                        max_decisions=cfg.max_decisions,temperature_decisions=cfg.temperature_decisions)
                    self.assertEqual(result["trace"],reference["trace"])
                list(pool.collect(jobs))
                self.assertEqual(pool.stats["cached_games"],4)
                self.assertEqual(pool.stats["submitted_games"],0)

    def test_accelerated_trainer_checkpoint_preserves_optimizer_rng_and_strict_resume(self):
        from riftlab_farm.train import train_run
        cfg=TrainingConfig(iterations=1,games=2,simulations=2,max_decisions=20,evaluate_games=2,
            evaluate_previous_games=2,evaluate_simulations=2,train_steps=2,batch_size=4,hidden=8,blocks=0,time_limit=120)
        with tempfile.TemporaryDirectory() as folder,runtime.activated(self.settings()):
            with BatchedPool(2,1,self.settings()) as pool:
                first=train_run(folder,cfg,engine_module=fixture,pool=pool,progress=lambda *a,**k:None)
                cfg.iterations=2
                second=train_run(folder,cfg,engine_module=fixture,pool=pool,progress=lambda *a,**k:None)
            self.assertEqual(first["latest_iteration"],1)
            self.assertEqual(second["latest_iteration"],2)
            _,payload=load_checkpoint(Path(folder)/second["latest_checkpoint"],provenance=second["provenance"])
            self.assertTrue(all(int(v["step"])==4 for v in payload["optimizer"]["state"].values()))
            self.assertIn("numpy",payload["rng_state"])

    def test_execution_transfer_preserves_real_model_optimizer_rng_and_replay_then_resumes(self):
        from riftbound_zero import game
        from riftlab_farm.train import train_run
        from riftlab_accel.migrate import fork_run
        from riftbound_zero.train import read_shard
        cfg=TrainingConfig(iterations=1,games=2,simulations=2,max_decisions=1600,evaluate_games=0,
            evaluate_previous_games=0,train_steps=2,batch_size=4,hidden=8,blocks=0,time_limit=120)
        game_config={"record_trace":False,"max_turns":200}
        with tempfile.TemporaryDirectory() as folder:
            source,target=Path(folder)/"source",Path(folder)/"target"
            initial=train_run(source,cfg,engine_module=game,game_config=game_config,workers=2,progress=lambda *a,**k:None)
            a,old=load_checkpoint(source/initial["latest_checkpoint"])
            result=fork_run(source,target,self.settings())
            self.assertEqual(result["status"],"passed")
            b,new=load_checkpoint(target/initial["latest_checkpoint"])
            for key,value in a.state_dict().items():self.assertTrue(torch.equal(value,b.state_dict()[key]))
            self.assertTrue(torch.equal(old["rng_state"]["torch"],new["rng_state"]["torch"]))
            self.assertEqual(old["rng_state"]["numpy"],new["rng_state"]["numpy"])
            for key,state in old["optimizer"]["state"].items():
                for name,value in state.items():self.assertTrue(torch.equal(value,new["optimizer"]["state"][key][name]))
            self.assertEqual(len(read_shard(source/'data/iter_0001.npz',old['provenance'])),
                             len(read_shard(target/'data/iter_0001.npz',new['provenance'])))
            with runtime.activated(self.settings()),BatchedPool(2,1,self.settings()) as pool:
                cfg.iterations=2
                resumed=train_run(target,cfg,pool=pool,game_config=game_config,progress=lambda *a,**k:None)
            _,payload=load_checkpoint(target/resumed["latest_checkpoint"])
            self.assertTrue(all(int(v['step'])==4 for v in payload['optimizer']['state'].values()))
            self.assertEqual(len(resumed['metrics']),1)
            self.assertEqual(resumed['metrics'][0]['iteration'],2)
            # A corrupted source replay cannot publish another continuation.
            import json
            records=source/'records/iter_0001.jsonl'
            lines=[json.loads(line) for line in records.read_text().splitlines()]
            lines[0]['trace'][0]['action']=-1
            records.write_text('\n'.join(json.dumps(line) for line in lines))
            with self.assertRaisesRegex(ValueError,'illegal action'):
                fork_run(source,Path(folder)/'rejected',self.settings())
            self.assertFalse((Path(folder)/'rejected').exists())

    def test_runtime_bridge_never_accepts_changed_game_or_search_semantics(self):
        from riftbound_zero import game
        from riftlab_farm.provenance import provenance_for
        saved=provenance_for(game,{})
        saved['runtime']={'python':'other','numpy':'other','torch':'other'}
        runtime.assert_semantics(saved,game,{})
        for key in ('engine_source_sha256','training_source_sha256','deck_sha256'):
            changed=copy.deepcopy(saved);changed[key]='changed'
            with self.assertRaisesRegex(ValueError,'semantics'):runtime.assert_semantics(changed,game,{})

    def test_launcher_shutdown_discards_unconsumed_large_ipc_replies(self):
        import subprocess,sys
        code="""
import numpy as np
from riftlab_accel.pool import BatchedPool
from riftlab_accel.runtime import execution_settings
from scripts.train_gpu import prepare_pool_shutdown
with BatchedPool(1,1,execution_settings('cpu')) as pool:
    prepare_pool_shutdown(pool)
    pool.replies[0].put(np.zeros(1_000_000,np.float32))
print('closed')
"""
        result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('closed',result.stdout)


if __name__ == "__main__":
    unittest.main()
