import copy
import unittest

import torch

from scripts.parallel_quick import (ParallelQuickEvaluator, aggregate, freeze_model,
                                   thaw_model, validate_response, IncompleteQuickEvaluation)


def without_seconds(result):
    result = copy.deepcopy(result)
    for record in result['records']:
        record.pop('seconds',None)
    return result


class ParallelQuickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def settings(self):
        from riftlab_accel.runtime import execution_settings
        from riftlab_stable.runtime import Settings as Base
        from riftlab_adaptive.runtime import Settings
        return execution_settings('cpu'), Base(value_smoothing=0), Settings()

    def test_spawned_checks_match_serial_traces_counts_and_pair_scores(self):
        from riftlab_noise.runtime import activated
        from riftlab_canonical.game import Game
        from riftlab_canonical.network import make_network
        from scripts.checkpoint_io import Evaluator
        from riftbound_zero.train import evaluate
        execution,base,settings = self.settings()
        model = make_network(hidden=8,blocks=0,seed=130)
        model._riftlab_fastplay = True
        other = make_network(hidden=8,blocks=0,seed=131)
        other._riftlab_fastplay = True
        candidate = Evaluator(model)
        kwargs = dict(pairs=1,seed=713_140,simulations=1,max_decisions=1600,game_config={'max_turns':200})
        with activated(execution,base,settings,noise_fraction=.1), \
             ParallelQuickEvaluator(execution,base,settings,workers=2) as parallel:
            for opponent in [None,Evaluator(other)]:
                serial = evaluate(Game,candidate,opponent=opponent,**kwargs)
                self.assertEqual(serial['completed_games'],2,serial)
                got = parallel(Game,candidate,opponent=opponent,**kwargs)
                self.assertEqual(without_seconds(got),without_seconds(serial))
                self.assertEqual(parallel.last_timing['games'],2)
            self.assertEqual(parallel.stats['calls'],2)
            self.assertEqual(parallel.stats['games'],4)
            processes = list(parallel.executor._processes.values())
        self.assertTrue(all(not process.is_alive() for process in processes))

    def test_incomplete_pair_is_never_scored(self):
        records = [dict(seed=9,network_seat=0,status='completed',outcome=[1.,0.]),
                   dict(seed=9,network_seat=1,status='failed',outcome=None),
                   dict(seed=10,network_seat=0,status='completed',outcome=[0.,1.]),
                   dict(seed=10,network_seat=1,status='completed',outcome=[0.,1.])]
        result = aggregate(records,pairs=2,seed=9)
        self.assertEqual(result['failed_games'],1)
        self.assertEqual(result['complete_seed_pairs'],1)
        self.assertEqual(result['scored_games'],2)
        self.assertEqual(result['score_rate'],.5)

    def test_immutable_snapshot_and_corruption_detection(self):
        from riftlab_canonical.network import make_network
        from riftlab_farm.pool import model_hash
        model = make_network(hidden=8,blocks=0,seed=39)
        model._riftlab_fastplay = True
        snapshot = freeze_model(model)
        with torch.no_grad():
            next(model.parameters()).add_(1)
        frozen = thaw_model(snapshot)
        self.assertEqual(model_hash(frozen),snapshot['weights_sha256'])
        self.assertNotEqual(model_hash(model),model_hash(frozen))
        self.assertTrue(frozen._riftlab_fastplay)
        broken = {**snapshot,'data':snapshot['data']+b'changed'}
        with self.assertRaisesRegex(ValueError,'bytes changed'):
            thaw_model(broken)

    def test_stale_worker_generation_is_rejected(self):
        job = dict(generation='new',index=0,candidate={'weights_sha256':'c'},opponent=None,seed=17,seat=0)
        response = dict(generation='old',index=0,candidate_sha256='c',opponent_sha256=None,
                        record=dict(seed=17,network_seat=0))
        with self.assertRaisesRegex(ValueError,'Stale'):
            validate_response(job,response)

    def test_zero_pairs_do_not_spawn_and_closed_pool_refuses_calls(self):
        from riftlab_canonical.game import Game
        execution,base,settings = self.settings()
        evaluator = ParallelQuickEvaluator(execution,base,settings,workers=2)
        result = evaluator(Game,None,pairs=0,seed=12,simulations=32,max_decisions=1600)
        self.assertEqual(result,aggregate([],pairs=0,seed=12))
        self.assertFalse(evaluator.executor._processes)
        evaluator.close()
        evaluator.close()
        with self.assertRaisesRegex(RuntimeError,'closed'):
            evaluator(Game,None,pairs=0,seed=12,simulations=32,max_decisions=1600)

    def test_spawned_decision_cap_retains_unscored_result(self):
        from riftlab_canonical.game import Game
        from riftlab_canonical.network import make_network
        from scripts.checkpoint_io import Evaluator
        execution,base,settings = self.settings()
        model = make_network(hidden=8,blocks=0,seed=71)
        model._riftlab_fastplay = True
        with ParallelQuickEvaluator(execution,base,settings,workers=2) as parallel:
            result = parallel(Game,Evaluator(model),pairs=1,seed=934,simulations=1,max_decisions=1,
                              game_config={'max_turns':200})
            self.assertEqual(result['truncated_games'],2)
            self.assertEqual(result['scored_games'],0)
            self.assertEqual(parallel(Game,None,pairs=0,seed=934,simulations=1,max_decisions=1)['attempted_games'],0)


if __name__ == '__main__':
    unittest.main()
