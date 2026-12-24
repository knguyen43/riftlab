import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.farm_io import atomic_json
from scripts.learner_budget import changed_config, configure, scheduled_holdouts, verify_profile
from tests.test_learner_training import profile
from riftlab_stable.validation import holdout_seeds


class LearnerBudgetTests(unittest.TestCase):
    def test_historical_reservations_and_new_split_are_preserved(self):
        old = profile()
        new = changed_config(old, 910, games=32, validation_games=6)
        from riftlab_stable import validation as stable
        from riftlab_adaptive import validation as adaptive
        from riftlab_canonical import validation as canonical
        with scheduled_holdouts(new):
            for module in [stable, adaptive, canonical]:
                for iteration, games, count in [(891, 16, 3), (892, 128, 3), (894, 128, 3),
                                                 (895, 128, 24), (910, 128, 24), (911, 32, 6)]:
                    self.assertEqual(module.holdout_seeds(1203, iteration, 32, 3),
                                     holdout_seeds(1203, iteration, games, count))
                self.assertEqual(len(module.holdout_seeds(1203, 911, 32, 3)), 6)
        self.assertIs(stable.holdout_seeds, holdout_seeds)
        self.assertEqual(old['training']['games'], 128)

    def test_mixed_replay_excludes_all_old_and_new_reserved_games(self):
        from riftlab_stable.validation import split_replay
        config = changed_config(profile(), 910, games=32, validation_games=6)
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)
            (run/'records').mkdir()
            (run/'data').mkdir()
            rows = []
            for i, games in [(909, 128), (910, 128), (911, 32)]:
                records = [{'seed':1203+i*1_000_000+j, 'status':'completed', 'trace':[{}]}
                           for j in range(games)]
                (run/f'records/iter_{i:04d}.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records))
                (run/f'data/iter_{i:04d}.npz').touch()
                rows.extend(range(games))
            context = {'run':run, 'iteration':911, 'source_iteration':359, 'training':config['training']}
            with scheduled_holdouts(config):
                train, heldout = split_replay(context, rows, 3)
            self.assertEqual(len(train), 104+104+26)
            self.assertEqual(len(heldout), 24+24+6)
            self.assertFalse({g['seed'] for g in train} & {g['seed'] for g in heldout})
            self.assertEqual(sum(g['iteration']==911 for g in train), 26)

    def fixture(self, run):
        config = profile()
        atomic_json(run/'config.json', config)
        atomic_json(run/'farm-init.json', config['initialization'])
        atomic_json(run/'summary.json', {'status':'complete', 'latest_iteration':895,
                                        'initialization':config['initialization']})
        atomic_json(run/'learner-ready.json', {'status':'ready'})
        (run/'models').mkdir()
        (run/'models/iter_0895.pt').write_bytes(b'unchanged checkpoint/optimizer/RNG')
        return config

    def test_configure_preserves_checkpoint_and_blocks_legacy_launcher(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)/'run'
            old = self.fixture(run)
            settings = configure(run)
            new = json.loads((run/'config.json').read_text())
            self.assertEqual(settings['training_games'], 26)
            self.assertEqual(new['provenance'], old['provenance'])
            self.assertEqual(new['training'], {**old['training'], 'games':32})
            self.assertEqual((run/'models/iter_0895.pt').read_bytes(), b'unchanged checkpoint/optimizer/RNG')
            self.assertFalse((run/'learner-ready.json').exists())
            self.assertTrue((run/'learner-budget-ready.json').exists())
            self.assertEqual(configure(run), settings)
            verify_profile(new)

    def test_transition_failure_restores_original_recipe_and_readiness(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)/'run'
            old = self.fixture(run)
            def fail_ready(path, value):
                if Path(path).name == 'learner-budget-ready.json':
                    raise OSError('fixture storage failure')
                return atomic_json(path, value)
            with patch('scripts.learner_budget.atomic_json', side_effect=fail_ready):
                with self.assertRaisesRegex(OSError, 'fixture storage failure'):
                    configure(run)
            self.assertEqual(json.loads((run/'config.json').read_text()), old)
            self.assertTrue((run/'learner-ready.json').exists())
            self.assertFalse((run/'learner-budget-ready.json').exists())

    def test_incomplete_iteration_and_changed_controller_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)/'run'
            old = self.fixture(run)
            atomic_json(run/'summary.json', {'status':'running', 'latest_iteration':895})
            with self.assertRaisesRegex(ValueError, 'committed boundary'):
                configure(run)
            self.assertEqual(json.loads((run/'config.json').read_text()), old)
        new = changed_config(profile(), 910, games=32, validation_games=6)
        new['initialization']['learner_budget_continuation']['controller_sources'] = {}
        with self.assertRaisesRegex(ValueError, 'controller changed'):
            verify_profile(new)

    def test_user_pause_prevents_pending_transition_from_restarting_training(self):
        from scripts.change_learner_budget import main
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory)/'run'
            self.fixture(run)
            out = run/'budget-change'
            out.mkdir()
            (out/'NO_RESUME').write_text('manual pause')
            with patch('sys.argv', ['change_learner_budget.py', '--run', str(run)]), \
                 patch('scripts.change_learner_budget.configure') as change, \
                 patch('scripts.change_learner_budget.start_logged') as start:
                main()
            change.assert_not_called()
            start.assert_not_called()
            self.assertEqual(json.loads((out/'status.json').read_text())['phase'], 'cancelled')


if __name__ == '__main__':
    unittest.main()
