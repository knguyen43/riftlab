import multiprocessing as mp
from pathlib import Path
import tempfile
import unittest
import json
import sys
from unittest.mock import patch

import torch

from scripts.benchmark_workers import choose_workers,warm_worker,main


class WorkerBenchmarkTests(unittest.TestCase):
    def test_duplicate_controller_cannot_restart_training_or_replace_active_status(self):
        with tempfile.TemporaryDirectory() as directory:
            run=Path(directory)/'run';run.mkdir();status=run/'worker-benchmark.json';status.write_text('{"owner":"original"}')
            args=['benchmark_workers.py','--run',str(run),'--output',str(Path(directory)/'duplicate'),'--apply']
            with patch.object(sys,'argv',args),patch('scripts.train_headless.run_lock',side_effect=RuntimeError('Already running')),patch(
                    'scripts.benchmark_workers.restart_trainer') as restart:
                with self.assertRaisesRegex(RuntimeError,'Already running'):main()
            restart.assert_not_called();self.assertEqual(json.loads(status.read_text()),{'owner':'original'})

    def test_selection_uses_two_complete_uncached_batches_per_count(self):
        rows=[{'workers':n,'seconds':t,'completed_games':16,'cached_games':0} for n,t in ((12,100),(16,85),(16,87),(12,98))]
        result=choose_workers(rows);self.assertEqual(result['selected_workers'],16)
        self.assertAlmostEqual(result['speedup_16_over_12'],198/172)
        rows[0]['cached_games']=1
        with self.assertRaises(ValueError):choose_workers(rows)
        with self.assertRaises(ValueError):choose_workers(rows[:3])

    def test_warmup_reaches_every_real_spawned_worker(self):
        from riftlab_accel.runtime import execution_settings
        from riftlab_stable.runtime import Settings as BaseSettings
        from riftlab_adaptive.runtime import Settings
        from riftlab_noise.runtime import activated,provenance_for
        from riftlab_noise.pool import NoisePool
        from riftlab_canonical.network import make_network,save_checkpoint
        from riftlab_stable.champion import publish
        from riftbound_zero.train import TrainingConfig
        torch.set_num_threads(1)
        execution=execution_settings('cpu',max_batch=4);base=BaseSettings(value_smoothing=0.,holdout_games=1)
        adaptive=Settings(validation_games=2,minimum_validation_games=1)
        config={'record_trace':False,'max_turns':200};p=provenance_for(None,config,execution,base,adaptive,noise_fraction=.1)
        cfg=TrainingConfig(games=2,simulations=2,hidden=8,blocks=0,max_decisions=8,evaluate_games=0,evaluate_previous_games=0)
        with tempfile.TemporaryDirectory() as folder:
            run=Path(folder);model=make_network(hidden=8,blocks=0,seed=5)
            save_checkpoint(run/'models/iter_0001.pt',model,provenance=p,iteration=1);publish(run,1,{'kind':'fixture'})
            with mp.get_context('spawn').Manager() as manager,activated(execution,base,adaptive,noise_fraction=.1):
                with NoisePool(2,1,execution,base,adaptive,run,noise_fraction=.1) as pool:
                    jobs=pool.jobs(run/'warmup',model,cfg,'riftlab_canonical.game',config,p,2,None)
                    barrier=manager.Barrier(2)
                    futures=[pool.executor.submit(warm_worker,j,barrier) for j in jobs]
                    self.assertEqual(len({f.result(timeout=60) for f in futures}),2)


if __name__=='__main__':unittest.main()
