from concurrent.futures import ThreadPoolExecutor
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen
import zipfile

import torch
import numpy as np

sys.path.insert(0,str(Path(__file__).parent))
fixture=importlib.import_module("farm_fixture")
from riftbound_zero import game as real_engine
from riftbound_zero.network import make_network, Evaluator
from riftbound_zero.train import TrainingConfig, episode
from riftlab_farm.client import FarmWorker
from riftlab_farm.pool import SelfPlayPool
from riftlab_farm.provenance import provenance_for
from riftlab_farm.remote import Broker, Coordinator, StaleLease


class RemoteFarmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def config(self,games=2):
        return TrainingConfig(games=games,simulations=2,max_decisions=20,hidden=8,blocks=0,seed=71)

    def test_remote_client_downloads_plays_uploads_and_preserves_seed_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            broker=Broker(root/"staging",lease_seconds=30)
            with Coordinator(broker,root/"token",port=0) as server, SelfPlayPool(0,broker=broker) as pool:
                model=make_network(hidden=8,blocks=0,seed=71)
                worker=FarmWorker(f"http://127.0.0.1:{server.server.server_port}",server.token,"test-remote-pc",root/"client",2,
                                  allowed_modules=(fixture.__name__,),log=lambda *a,**k:None)
                with ThreadPoolExecutor(1) as threads:
                    task=threads.submit(worker.run,max_jobs=4,poll_seconds=.05)
                    for iteration in (1,2):
                        if iteration==2:
                            with torch.no_grad():
                                next(model.parameters()).add_(.01)
                        jobs=pool.jobs(root/f"jobs-{iteration}",model,self.config(),fixture.__name__,{},provenance_for(fixture,{}),iteration,None)
                        actual=list(pool.collect(jobs))
                        self.assertEqual([r["seed"] for r in actual],[j["seed"] for j in jobs])
                    result=task.result(timeout=20)
                self.assertEqual(result["accepted"],4)
                self.assertEqual(pool.stats["remote_games"],2)
                self.assertEqual(pool.stats["local_games"],0)
                self.assertEqual([r["seed"] for r in actual],[j["seed"] for j in jobs])
                self.assertTrue(all(r["status"]=="completed" for r in actual))
                self.assertTrue(all(r["farm"]["worker"]=="test-remote-pc" for r in actual))
                self.assertEqual(list((root/"client/jobs").glob("*/samples.npz")),[])

    def test_authentication_and_lease_expiry_prevent_unauthorized_or_late_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            broker=Broker(root/"stage",lease_seconds=.01)
            with Coordinator(broker,root/"token",port=0) as server:
                origin=f"http://127.0.0.1:{server.server.server_port}"
                with self.assertRaises(HTTPError) as error:
                    urlopen(origin+"/v1/status")
                self.assertEqual(error.exception.code,401)
                broker.begin([{"job_id":"a"}])
                first=broker.claim("lost-pc")
                time.sleep(.02)
                replacement=broker.claim("replacement-pc")
                self.assertNotEqual(first["lease"],replacement["lease"])
                with self.assertRaises(StaleLease):
                    broker.heartbeat("a",first["lease"])
                self.assertEqual(broker.status()["expired_leases"],1)

    def test_unsafe_upload_is_rejected_and_job_is_requeued(self):
        with tempfile.TemporaryDirectory() as tmp:
            broker=Broker(Path(tmp)/"stage")
            broker.begin([{"job_id":"a","folder":str(Path(tmp)/"job")}])
            job=broker.claim("pc")
            payload=io.BytesIO()
            with zipfile.ZipFile(payload,"w") as z:
                z.writestr("../escape.txt","no")
            with self.assertRaisesRegex(ValueError,"three named"):
                broker.upload("a",job["lease"],payload.getvalue())
            self.assertFalse((Path(tmp)/"escape.txt").exists())
            self.assertIsNotNone(broker.claim("another-pc"))
            self.assertEqual(broker.refused,1)

    def test_disconnected_remote_lease_is_completed_by_local_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            broker=Broker(root/"stage",lease_seconds=.01)
            model=make_network(hidden=8,blocks=0)
            with SelfPlayPool(1,broker=broker) as pool:
                jobs=pool.jobs(root/"jobs",model,self.config(games=1),fixture.__name__,{},provenance_for(fixture,{}),1,None)
                original=broker.begin
                def take_and_disconnect(items):
                    original(items)
                    broker.claim("disconnected-pc")
                broker.begin=take_and_disconnect
                results=list(pool.collect(jobs))
                self.assertEqual(len(results),1)
                self.assertEqual(results[0]["status"],"completed")
                self.assertEqual(pool.stats["local_games"],1)
                self.assertEqual(pool.stats["expired_leases"],1)

    def test_real_irelia_game_over_http_matches_serial_reference(self):
        cfg=self.config(games=1)
        cfg.max_decisions=1600
        config={"record_trace":False,"max_turns":200}
        model=make_network(hidden=8,blocks=0,seed=71)
        expected=episode(real_engine.Game,Evaluator(model),seed=cfg.seed+1_000_000,
                         simulations=cfg.simulations,max_decisions=cfg.max_decisions,
                         temperature_decisions=cfg.temperature_decisions,game_config=config)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            broker=Broker(root/"stage")
            with Coordinator(broker,root/"token",port=0) as server, SelfPlayPool(0,broker=broker) as pool:
                jobs=pool.jobs(root/"jobs",model,cfg,real_engine.__name__,config,provenance_for(real_engine,config),1,None)
                worker=FarmWorker(f"http://127.0.0.1:{server.server.server_port}",server.token,"irelia-remote",root/"pc",1,log=lambda *a,**k:None)
                with ThreadPoolExecutor(1) as threads:
                    task=threads.submit(worker.run,max_jobs=1,poll_seconds=.05)
                    result=list(pool.collect(jobs))[0]
                    task.result(timeout=20)
                self.assertEqual(result["status"],"completed")
                self.assertEqual(expected["trace"],result["trace"])
                self.assertEqual(expected["outcome"],result["outcome"])
                for a,b in zip(expected["samples"],result["samples"]):
                    for key in ("x","policy","value"):
                        np.testing.assert_array_equal(a[key],b[key])

    def test_incompatible_worker_releases_lease_without_fetching_a_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            broker=Broker(root/"stage")
            broker.begin([{"job_id":"a"*64,"engine_module":"not_allowed"}])
            with Coordinator(broker,root/"token",port=0) as server:
                worker=FarmWorker(f"http://127.0.0.1:{server.server.server_port}",server.token,"wrong-source",root/"pc",1,log=lambda *a,**k:None)
                with self.assertRaisesRegex(ValueError,"unsupported engine"):
                    worker.run(max_jobs=1,poll_seconds=.01)
                self.assertIsNotNone(broker.claim("another-pc"))


if __name__=="__main__":
    unittest.main()
