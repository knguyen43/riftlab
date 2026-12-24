import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.farm_io import atomic_json
from scripts.learner_budget import changed_config
from scripts.efficient_runtime import configure, verify_profile
from tests.test_learner_training import profile


class EfficientRuntimeTests(unittest.TestCase):
    def fixture(self, run):
        config = profile()
        config['provenance']['acceleration'] = {'execution': {'backend': 'directml'}}
        config = changed_config(config, 895, games=32, validation_games=6)
        atomic_json(run/'config.json', config)
        atomic_json(run/'farm-init.json', config['initialization'])
        atomic_json(run/'summary.json', {'status': 'complete', 'latest_iteration': 896,
                                        'initialization': config['initialization']})
        atomic_json(run/'learner-budget-ready.json', {'status': 'ready'})
        (run/'models').mkdir()
        (run/'models/iter_0896.pt').write_bytes(b'exact checkpoint with Adam and RNG')
        return config

    def test_transition_preserves_recipe_provenance_and_checkpoint_and_blocks_old_launcher(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)/'run'
            before = self.fixture(run)
            settings = configure(run, selfplay_inference='local_cpu')
            after = json.loads((run/'config.json').read_text())
            self.assertEqual(before['training'], after['training'])
            self.assertEqual(before['provenance'], after['provenance'])
            self.assertEqual((run/'models/iter_0896.pt').read_bytes(), b'exact checkpoint with Adam and RNG')
            self.assertEqual(settings['quick_workers'], 4)
            self.assertFalse((run/'learner-budget-ready.json').exists())
            self.assertTrue((run/'efficient-ready.json').exists())
            self.assertEqual(configure(run, selfplay_inference='local_cpu'), settings)
            verify_profile(after)
            after['training']['simulations'] = 64
            with self.assertRaises(ValueError):
                verify_profile(after)

    def test_incomplete_boundary_and_incomplete_benchmark_cannot_change_recipe(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)/'run'
            before = self.fixture(run)
            atomic_json(run/'summary.json', {'status': 'running', 'latest_iteration': 896})
            with self.assertRaisesRegex(ValueError, 'complete committed'):
                configure(run, selfplay_inference='shared_directml')
            atomic_json(run/'summary.json', {'status': 'complete', 'latest_iteration': 896})
            benchmark = Path(directory)/'benchmark.json'
            atomic_json(benchmark, {'status': 'running'})
            with self.assertRaisesRegex(ValueError, 'benchmark is incomplete'):
                configure(run, selfplay_inference='local_cpu', benchmark=benchmark)
            atomic_json(benchmark, {'status': 'complete', 'plan': {'source_latest_iteration': 895}})
            with self.assertRaisesRegex(ValueError, 'does not match'):
                configure(run, selfplay_inference='local_cpu', benchmark=benchmark)
            self.assertEqual(json.loads((run/'config.json').read_text()), before)
            self.assertTrue((run/'learner-budget-ready.json').exists())

    def test_failed_metadata_write_restores_old_launcher_and_config(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)/'run'
            before = self.fixture(run)
            def write(path, value):
                if Path(path).name == 'efficient-ready.json':
                    raise OSError('fixture write failure')
                return atomic_json(path, value)
            with patch('scripts.efficient_runtime.atomic_json', side_effect=write):
                with self.assertRaisesRegex(OSError, 'fixture write failure'):
                    configure(run, selfplay_inference='shared_directml')
            self.assertEqual(json.loads((run/'config.json').read_text()), before)
            self.assertTrue((run/'learner-budget-ready.json').exists())
            self.assertFalse((run/'efficient-ready.json').exists())


if __name__ == '__main__':
    unittest.main()
