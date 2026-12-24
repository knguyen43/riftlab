import copy
from pathlib import Path
import tempfile
import unittest

from scripts.benchmark_runtime import compare_trials, trial_order


def row(route, block, *, seconds=10., trace='same'):
    return {'route':route, 'block':block, 'seconds':seconds, 'cached_games':0,
            'completed_games':2, 'trace_hashes':{'1':trace, '2':'same'},
            'simulations':32, 'decisions':100, 'performed_simulations':3200}


class RuntimeBenchmarkTests(unittest.TestCase):
    def test_abba_order_and_strict_matched_work_winner(self):
        self.assertEqual(trial_order(2), [('local_cpu',0), ('directml',0), ('directml',1), ('local_cpu',1)])
        rows = [row(route, block, seconds=5 if route=='local_cpu' else 10)
                for route,block in trial_order(2)]
        result = compare_trials(rows, 2, 2)
        self.assertTrue(result['matched_actual_work'])
        self.assertEqual(result['recommended_route'], 'local_cpu')
        self.assertEqual(result['directml_over_cpu_time_ratio'], 2)

    def test_rounding_divergence_is_reported_without_claiming_exact_winner(self):
        rows = [row('local_cpu',0), row('directml',0,trace='rounding-divergence')]
        result = compare_trials(rows, 1, 2)
        self.assertFalse(result['matched_actual_work'])
        self.assertIsNone(result['recommended_route'])
        self.assertEqual(result['comparisons'][0]['identical_traces'], 1)
        rows[1]['trace_hashes']['1']='same'
        rows[1]['performed_simulations']+=32
        self.assertFalse(compare_trials(rows,1,2)['matched_actual_work'])

    def test_incomplete_cached_different_seed_or_budget_is_not_a_valid_comparison(self):
        for field,value in [('cached_games',1), ('completed_games',1), ('simulations',16)]:
            rows = [row('local_cpu',0),row('directml',0)]
            rows[1][field]=value
            with self.assertRaises(ValueError):compare_trials(rows,1,2)
        rows=[row('local_cpu',0),row('directml',0)]
        rows[1]['trace_hashes']={'2':'same','3':'same'}
        with self.assertRaisesRegex(ValueError,'deals'):compare_trials(rows,1,2)
        with self.assertRaises(ValueError):compare_trials(rows[:1],1,2)

    def test_spawned_local_cpu_preserves_shared_cpu_search_and_provenance(self):
        import torch
        from riftbound_zero.train import TrainingConfig
        from riftlab_canonical import game
        from riftlab_canonical.network import make_network
        from riftlab_accel.runtime import execution_settings
        from riftlab_noise.runtime import activated, provenance_for
        from riftlab_noise.pool import NoisePool
        from riftlab_stable.runtime import Settings as Base
        from riftlab_adaptive.runtime import Settings
        from scripts.local_cpu_pool import CpuNoisePool
        from scripts.farm_io import atomic_json
        from riftlab_farm.pool import file_hash
        torch.set_num_threads(1)
        execution=execution_settings('cpu')
        base,adaptive=Base(value_smoothing=0),Settings()
        model=make_network(hidden=8,blocks=0,seed=7)
        cfg=TrainingConfig(games=2,simulations=2,max_decisions=8,hidden=8,blocks=0,torch_threads=1)
        with tempfile.TemporaryDirectory() as directory, activated(execution,base,adaptive,noise_fraction=.1):
            run=Path(directory)
            provenance=provenance_for(game,{'max_turns':200},execution,base,adaptive,noise_fraction=.1)
            # Both routes freeze this exact champion, rather than silently
            # accepting a different latest candidate passed by the caller.
            from riftlab_fastplay.network import save_checkpoint
            source=run/'models/iter_0001.pt'
            save_checkpoint(source,model,provenance=provenance,iteration=1)
            atomic_json(run/'champion.json',{'iteration':1,'checkpoint':'models/iter_0001.pt','sha256':file_hash(source)})
            records=[]
            for label,pool_type in [('cpu',CpuNoisePool),('shared',NoisePool)]:
                with pool_type(2,1,execution,base,adaptive,run,noise_fraction=.1) as pool:
                    jobs=pool.jobs(run/label,model,cfg,game.__name__,{'max_turns':200},provenance,2,None)
                    actual=list(pool.collect(jobs))
                    self.assertTrue(all(j['provenance']==provenance for j in jobs))
                    self.assertEqual(pool.stats['cached_games'],0)
                    self.assertEqual(len(actual),2)
                    if label=='cpu':
                        self.assertEqual(pool.stats['execution']['inference_route'],'local_cpu')
                        self.assertFalse(hasattr(pool,'service'))
                        self.assertTrue(all(r['actor']['iteration']==1 for r in actual))
                    records.append(actual)
            for left,right in zip(*records):
                self.assertEqual(left['trace'],right['trace'])
                self.assertEqual(left['outcome'],right['outcome'])
                self.assertEqual(left['fastplay'],right['fastplay'])
                self.assertEqual(left['selfplay_root_noise_fraction'],.1)


if __name__=='__main__':
    unittest.main()
