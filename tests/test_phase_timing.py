import importlib
import json
from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import torch

from scripts.timed_training import PhaseClock, train_run, _Observer, _instrument
from riftbound_zero.network import load_checkpoint, make_network, Evaluator
from riftbound_zero.train import TrainingConfig
from riftlab_farm.pool import SelfPlayPool
import riftlab_farm.train as farm

class FakeClock:
    def __init__(self):
        self.value = 0.

    def __call__(self):
        return self.value


class PhaseTimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        # Real provenance hashes every sibling engine .py file. Isolate this
        # fixture from other concurrently edited tests in a shared workspace.
        cls.fixture_directory = tempfile.TemporaryDirectory(prefix='phase-engine-')
        root = Path(cls.fixture_directory.name)
        (root/'phase_timing_fixture.py').write_text((Path(__file__).parent/'farm_fixture.py').read_text())
        sys.path.insert(0, str(root))
        cls.fixture = importlib.import_module('phase_timing_fixture')

    @classmethod
    def tearDownClass(cls):
        sys.modules.pop('phase_timing_fixture', None)
        sys.path.remove(cls.fixture_directory.name)
        cls.fixture_directory.cleanup()

    def without_timing(self, value):
        if isinstance(value, dict):
            return {k:self.without_timing(v) for k,v in value.items() if k not in ('seconds','elapsed_seconds')}
        if isinstance(value, list):
            return [self.without_timing(v) for v in value]
        return value

    def config(self, iterations=1):
        return TrainingConfig(iterations=iterations, games=2, simulations=2,
            evaluate_games=2, evaluate_previous_games=2, evaluate_simulations=2,
            max_decisions=20, train_steps=2, hidden=8, blocks=0, batch_size=4,
            seed=19, time_limit=120, temperature_decisions=1600)

    def test_nested_timings_are_exclusive_and_add_up(self):
        clock = FakeClock()
        timer = PhaseClock(clock)
        with timer.measure('learner_overhead'):
            clock.value += 2
            with timer.measure('optimizer'):
                clock.value += 3
            clock.value += 4
        clock.value += 1
        report = timer.snapshot()
        self.assertEqual(report['inclusive_phase_seconds'], {'optimizer':3., 'learner_overhead':9.})
        self.assertEqual(report['phase_seconds'], {'optimizer':3., 'learner_overhead':6., 'other':1.})
        self.assertEqual(report['accounted_seconds'], report['iteration_total_seconds'])

    def test_learner_optimizer_and_diagnostics_are_separated_without_double_counting(self):
        import riftlab_accel.training as acceleration
        import riftlab_stable.validation as stable
        import riftlab_canonical.validation as canonical
        import riftlab_selection.training as selection
        import scripts.learner_training as learner
        clock = FakeClock()
        def tick(*args, **kwargs):
            clock.value += 1
        def optimize(*args, **kwargs):
            stable.split_replay()
            canonical.load_bank()
            learner.finite_state()
            selection.metrics(); selection.metrics()
            learner.atomic_json()
            canonical.update_bank()
            acceleration.optimize()
            learner.finite_state()
            selection.metrics(); selection.metrics()
        observer = _Observer(Path('unused'))
        observer.begin(1)
        observer.timer = PhaseClock(clock)
        with ExitStack() as patches:
            for module,name in [(stable,'split_replay'),(canonical,'load_bank'),
                    (selection,'metrics'),(learner,'finite_state'),(learner,'atomic_json'),
                    (acceleration,'optimize')]:
                patches.enter_context(patch.object(module,name,tick))
            patches.enter_context(patch.object(canonical,'update_bank',lambda:canonical.load_bank()))
            patches.enter_context(patch.object(farm,'optimize',optimize))
            with _instrument(observer):
                farm.optimize()
        report = observer.timer.snapshot()
        self.assertEqual(report['phase_seconds']['optimizer'], 1.)
        self.assertEqual(report['phase_seconds']['validation_before'], 2.)
        self.assertEqual(report['phase_seconds']['validation_after'], 2.)
        self.assertEqual(report['phase_seconds']['validation_bank_read'], 2.)
        self.assertEqual(report['phase_seconds']['validation_bank_update'], 0.)
        self.assertEqual(report['inclusive_phase_seconds']['validation_bank_update'], 1.)
        self.assertEqual(report['phase_seconds']['finite_checks'], 2.)
        self.assertEqual(report['phase_seconds']['learner_overhead'], 0.)
        self.assertEqual(report['accounted_seconds'], report['iteration_total_seconds'])

    def test_identical_model_quick_check_still_skips_without_rng_changes(self):
        from scripts.evaluation_cache import QuickChecks
        from riftbound_zero.train import evaluate
        import random
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            cfg = self.config()
            checks = QuickChecks(run, {'provenance':{}}, evaluate)
            model = make_network(hidden=8, blocks=0, seed=19)
            observer = _Observer(run)
            observer.begin(1)
            python_rng, torch_rng = random.getstate(), torch.get_rng_state()
            with checks.iteration(cfg), patch.object(farm,'evaluate',checks), _instrument(observer):
                result = farm.evaluate(self.fixture.Game, Evaluator(model), pairs=1, seed=10,
                    simulations=2, max_decisions=20, opponent=Evaluator(model))
                self.assertEqual(cfg.evaluate_previous_games, 0)
            self.assertTrue(result['skipped'])
            self.assertEqual(result['new_games'], 0)
            self.assertEqual(result['attempted_games'], 0)
            self.assertEqual(random.getstate(), python_rng)
            torch.testing.assert_close(torch.get_rng_state(), torch_rng, rtol=0, atol=0)
            self.assertEqual(observer.timer.snapshot()['phase_calls']['quick_previous'], 1)

    def same_state(self, left, right):
        for key in left['state_dict']:
            torch.testing.assert_close(left['state_dict'][key], right['state_dict'][key], rtol=0, atol=0)
        self.assertEqual(left['optimizer']['param_groups'], right['optimizer']['param_groups'])
        for key, state in left['optimizer']['state'].items():
            for name, value in state.items():
                torch.testing.assert_close(value, right['optimizer']['state'][key][name], rtol=0, atol=0)
        self.assertEqual(left['rng_state']['python'], right['rng_state']['python'])
        self.assertEqual(left['rng_state']['numpy'], right['rng_state']['numpy'])
        torch.testing.assert_close(left['rng_state']['torch'], right['rng_state']['torch'], rtol=0, atol=0)

    def test_real_training_and_resume_preserve_weights_adam_rng_and_results(self):
        with tempfile.TemporaryDirectory() as directory:
            left, right = Path(directory)/'reference', Path(directory)/'timed'
            with SelfPlayPool(1) as pool:
                farm.train_run(left, self.config(2), engine_module=self.fixture, pool=pool, progress=lambda *a,**k:None)
            with SelfPlayPool(1) as pool:
                train_run(right, self.config(), engine_module=self.fixture, pool=pool, progress=lambda *a,**k:None)
                summary = train_run(right, self.config(2), engine_module=self.fixture, pool=pool, progress=lambda *a,**k:None)
            self.assertEqual(summary['status'], 'complete')
            for iteration in [1, 2]:
                _, expected = load_checkpoint(left/f'models/iter_{iteration:04d}.pt')
                _, actual = load_checkpoint(right/f'models/iter_{iteration:04d}.pt')
                self.same_state(expected, actual)
                for name in ['evaluation_random','evaluation_previous']:
                    self.assertEqual(expected['extra']['metrics'][name], actual['extra']['metrics'][name])
                for name in ['random','previous']:
                    self.assertEqual(self.without_timing(json.loads((left/f'eval/iter_{iteration:04d}-{name}.json').read_text())),
                                     self.without_timing(json.loads((right/f'eval/iter_{iteration:04d}-{name}.json').read_text())))
                report = json.loads((right/f'timing/iter_{iteration:04d}.json').read_text())
                self.assertTrue(report['checkpoint_committed'])
                self.assertEqual(report['status'], 'complete')
                self.assertAlmostEqual(sum(report['phase_seconds'].values()), report['iteration_total_seconds'])
                for name in ['selfplay_preparation','selfplay','shard_write','replay_read',
                             'learner_overhead','quick_random','quick_previous','checkpoint_commit','bookkeeping']:
                    self.assertGreaterEqual(report['phase_seconds'][name], 0)
                # Complete post-commit durations live only in the sidecar. The
                # embedded checkpoint and JSONL metrics retain identical links.
                committed = actual['extra']['metrics']
                logged = next(json.loads(line) for line in (right/'metrics.jsonl').read_text().splitlines()
                              if json.loads(line)['iteration'] == iteration)
                self.assertEqual(committed, logged)
                self.assertEqual(committed['phase_timing']['report'], f'timing/iter_{iteration:04d}.json')

    def test_failed_evaluation_never_commits_and_hooks_are_restored(self):
        previous_optimizer, previous_writer = farm.optimize, farm.write_shard
        def failed(*args, **kwargs):
            return {'records':[], 'failed_games':1, 'aborted_games':0}
        with tempfile.TemporaryDirectory() as directory, SelfPlayPool(1) as pool, patch.object(farm,'evaluate',failed):
            run = Path(directory)/'failed'
            with self.assertRaisesRegex(RuntimeError, 'refusing to commit'):
                train_run(run, self.config(), engine_module=self.fixture, pool=pool, progress=lambda *a,**k:None)
            self.assertEqual(list((run/'models').glob('*.pt')), [])
            report = json.loads((run/'timing/iter_0001.json').read_text())
            self.assertFalse(report['checkpoint_committed'])
            self.assertEqual(report['status'], 'failed')
            self.assertIs(farm.evaluate, failed)
        self.assertIs(farm.optimize, previous_optimizer)
        self.assertIs(farm.write_shard, previous_writer)

    def test_checkpoint_recovers_after_metrics_append_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            reference, recovered = Path(directory)/'reference', Path(directory)/'recovered'
            with SelfPlayPool(1) as pool:
                farm.train_run(reference, self.config(2), engine_module=self.fixture, pool=pool, progress=lambda *a,**k:None)
            append = farm._append_json
            def fail_metrics(path, value):
                if Path(path).name == 'metrics.jsonl':
                    raise OSError('fixture metadata failure after commit')
                return append(path, value)
            with SelfPlayPool(1) as pool, patch.object(farm,'_append_json',fail_metrics):
                with self.assertRaisesRegex(OSError, 'fixture metadata failure'):
                    train_run(recovered, self.config(), engine_module=self.fixture, pool=pool, progress=lambda *a,**k:None)
            self.assertTrue((recovered/'models/iter_0001.pt').exists())
            report = json.loads((recovered/'timing/iter_0001.json').read_text())
            self.assertEqual(report['status'], 'failed')
            self.assertTrue(report['checkpoint_committed'])
            with SelfPlayPool(1) as pool:
                train_run(recovered, self.config(2), engine_module=self.fixture, pool=pool, progress=lambda *a,**k:None)
            _, expected = load_checkpoint(reference/'models/iter_0002.pt')
            _, actual = load_checkpoint(recovered/'models/iter_0002.pt')
            self.same_state(expected, actual)
            self.assertEqual(len((recovered/'metrics.jsonl').read_text().splitlines()), 2)


if __name__ == '__main__':
    unittest.main()
