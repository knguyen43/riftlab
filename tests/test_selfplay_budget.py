"""Budget transitions must retain reservations, learner state and Elo evidence."""
import copy
import json
from pathlib import Path
import random
import tempfile
import unittest

import numpy as np
import torch

from scripts.farm_io import atomic_json
from scripts.selfplay_budget import controller_hashes, games_at, initialize, scheduled_holdouts, verify_profile
from scripts.search_budget import controller_hashes as search_controllers
from scripts.elo_ladder import Ladder, file_sha
from scripts.elo_screening import confirmation_request, maybe_promote
from scripts.track_elo import make_batch
from riftlab_stable.champion import publish
from riftlab_stable.runtime import Settings as BaseSettings
from riftlab_stable.validation import holdout_seeds
from tests import test_value_objective as fixtures
from tests.test_elo import pair


class SelfplayBudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def profile(self):
        return {'training': {'seed': 1203, 'games': 128, 'simulations': 32, 'evaluate_simulations': 32},
                'initialization': {'search_budget_continuation': {
                    'selfplay_simulations': 32, 'evaluation_simulations': 32,
                    'controller_sources': search_controllers()}, 'selfplay_budget_continuation': {
                        'source_iteration': 891, 'controller_sources': controller_hashes(),
                        'game_budgets': [{'from_iteration': 1, 'games': 16},
                                         {'from_iteration': 892, 'games': 128}]}}}

    def test_historical_and_new_reservations_remain_disjoint_from_training(self):
        import riftlab_stable.validation as stable
        import riftlab_adaptive.validation as adaptive
        import riftlab_canonical.validation as canonical
        config = self.profile()
        originals = [module.holdout_seeds for module in (stable, adaptive, canonical)]
        expected = {(i, n): holdout_seeds(1203, i, n, 3)
                    for i, n in [(890, 16), (891, 16), (892, 128)]}
        # Increasing n silently changes old reservations without this adapter.
        self.assertNotEqual(expected[(891, 16)], holdout_seeds(1203, 891, 128, 3))
        with tempfile.TemporaryDirectory() as directory, scheduled_holdouts(config):
            run = Path(directory)
            (run / 'data').mkdir(); (run / 'records').mkdir()
            rows, intended_validation = [], set()
            for iteration, games in [(890, 16), (891, 16), (892, 128)]:
                records = []
                for index in range(games):
                    seed = 1203 + iteration * 1_000_000 + index
                    records.append({'status': 'completed', 'trace': [0], 'seed': seed})
                    rows.append({'seed': seed})
                intended_validation.update(expected[(iteration, games)])
                (run / f'data/iter_{iteration:04d}.npz').touch()
                (run / f'records/iter_{iteration:04d}.jsonl').write_text(
                    ''.join(json.dumps(record) + '\n' for record in records))
                for module in (stable, adaptive, canonical):
                    self.assertEqual(module.holdout_seeds(1203, iteration, 128, 3), expected[(iteration, games)])
            context = {'run': run, 'iteration': 892, 'source_iteration': 359,
                       'training': {**config['training'], 'replay_iterations': 3}}
            training, validation = stable.split_replay(context, rows, 3)
            self.assertEqual(len(training), 151)
            self.assertEqual({g['seed'] for g in validation}, intended_validation)
            self.assertFalse({g['seed'] for g in training} & intended_validation)
        for module, original in zip((stable, adaptive, canonical), originals):
            self.assertIs(module.holdout_seeds, original)

    def test_invalid_schedule_or_changed_controller_is_rejected(self):
        config = self.profile()
        verify_profile(config)
        config['initialization']['selfplay_budget_continuation']['controller_sources'] = {}
        with self.assertRaisesRegex(ValueError, 'controller changed'):
            verify_profile(config)
        for schedule in [[], [{'from_iteration': 2, 'games': 128}],
                         [{'from_iteration': 1, 'games': 16}, {'from_iteration': 1, 'games': 128}]]:
            with self.assertRaises(ValueError):
                games_at(schedule, 900)

    def test_small_elo_screen_still_requires_full_confirmation(self):
        from dataclasses import asdict
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory); (run / 'models').mkdir()
            settings = BaseSettings(value_smoothing=0.)
            provenance = {'engine_version': 'fixture', 'game_config': {},
                          'stability': {'settings': asdict(settings)}}
            infos = {}
            for iteration in (1, 2):
                path = run / f'models/iter_{iteration:04d}.pt'; path.write_bytes(str(iteration).encode())
                infos[iteration] = {'iteration': iteration, 'path': str(path), 'sha256': file_sha(path),
                                    'provenance': provenance}
            atomic_json(run / 'config.json', {'training': {'evaluate_simulations': 32}, 'provenance': provenance})
            publish(run, 1, {'kind': 'fixture'})
            ladder = Ladder(run, infos[2], 32); ladder.register(infos[1])
            plan = make_batch(ladder, infos[2], [infos[1]], 4, random_pairs=4, network_first=True)
            self.assertEqual(len(plan['jobs']), 8)
            self.assertEqual(sum(j['label'] == 'random' for j in plan['jobs']), 4)
            for seed in range(4):
                ladder.add_pair(pair(seed, (1, 1), label='iter_0001'), infos[2], infos[1])
            ladder.publish()
            request = confirmation_request(ladder, plan, enabled=True, screen_pairs=4)
            self.assertEqual(request['pairs'], 60)
            self.assertEqual(maybe_promote(run, settings, simulations=32)['iteration'], 1)
            self.assertIsNone(confirmation_request(ladder, {**plan, 'purpose': 'promotion_confirmation'},
                                                   enabled=True, screen_pairs=4))

    def test_migration_preserves_checkpoint_replay_validation_and_same_protocol_elo(self):
        from riftlab_canonical.network import make_network, save_checkpoint, load_checkpoint
        from riftlab_canonical.data import write_shard
        from riftlab_canonical.validation import store_game
        from scripts.evaluate_strength import input_model
        fixture = fixtures.ValueObjectiveTests()
        config = fixture.config(); cfg = config['training']; provenance = config['provenance']
        cfg.update(simulations=32, evaluate_simulations=32)
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory) / 'old', Path(directory) / 'new'
            source.mkdir(); (source / 'records').mkdir()
            rows, records, groups = [], [], []
            for seed in [cfg['seed'] + 2_000_000 + i for i in range(2)]:
                game_rows, record = fixture.game(seed, provenance['game_config'])
                rows.extend(game_rows); records.append(record)
                groups.append({'seed': seed, 'iteration': 2, 'rows': game_rows})
            (source / 'records/iter_0002.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in records))
            write_shard(source / 'data/iter_0002.npz', rows, provenance)
            reserved = next(iter(holdout_seeds(cfg['seed'], 2, 2, 1)))
            index = next(i for i, g in enumerate(groups) if g['seed'] == reserved)
            item = store_game(source, groups[index], records[index], provenance, 'selfplay')
            atomic_json(source / 'canonical-bootstrap.json', {'seeds': []})
            atomic_json(source / 'validation/bank.json', {'version': 2, 'origin': 1, 'provenance': provenance,
                        'games': [item], 'seen': [reserved]})
            init = {'source_iteration': 1, 'reference_iteration': 1, 'validation_origin_iteration': 1,
                    'optimizer_steps': 1, 'bootstrap_sha256': file_sha(source / 'canonical-bootstrap.json'),
                    'search_budget_continuation': {'selfplay_simulations': 32, 'evaluation_simulations': 32,
                                                   'controller_sources': search_controllers()}}
            config.update(format='riftbound-zero-reference-run', version=1, initialization=init)
            metric = {'iteration': 2, 'training': {'accepted_steps': 0, 'steps': 2}}
            atomic_json(source / 'config.json', config)
            atomic_json(source / 'summary.json', {'status': 'complete', 'latest_iteration': 2, 'metrics': [metric],
                        'provenance': provenance, 'initialization': init, 'latest_checkpoint': 'models/iter_0002.pt'})
            (source / 'metrics.jsonl').write_text(json.dumps(metric) + '\n')
            model = make_network(hidden=8, blocks=0, seed=4)
            optimizer = torch.optim.AdamW(model.parameters(), lr=cfg['learning_rate'])
            sum(v.square().sum() for v in model.parameters()).backward(); optimizer.step()
            rng = {'python': random.Random(4).getstate(), 'numpy': np.random.default_rng(4).bit_generator.state,
                   'torch': torch.get_rng_state()}
            for iteration in (1, 2):
                save_checkpoint(source / f'models/iter_{iteration:04d}.pt', model, provenance=provenance,
                                iteration=iteration, optimizer=optimizer, rng_state=rng)
            publish(source, 1, {'kind': 'fixture'})
            candidate = input_model(source / 'models/iter_0002.pt')
            opponent = input_model(source / 'models/iter_0001.pt')
            ladder = Ladder(source, candidate, 32)
            ladder.add_pair(pair(30), candidate, None)
            pending = make_batch(ladder, candidate, [opponent], 4, random_pairs=4)
            original = {str(p.relative_to(source)): file_sha(p) for p in source.rglob('*')
                        if p.is_file() and p.name != '.train.lock'}
            report = initialize(source, target)
            changed = json.loads((target / 'config.json').read_text())
            verify_profile(changed)
            self.assertEqual(changed['training'], {**cfg, 'games': 128})
            self.assertEqual(changed['provenance'], provenance)
            self.assertFalse((target / 'search32-ready.json').exists())
            self.assertTrue((target / 'selfplay-ready.json').exists())
            with scheduled_holdouts(changed):
                from riftlab_canonical.validation import update_bank
                bank = update_bank(target, [], provenance, 1, changed['training'],
                                   BaseSettings(**provenance['stability']['settings']), 2)
                self.assertEqual([g['seed'] for g in bank], [reserved])
            _, old = load_checkpoint(source / 'models/iter_0002.pt')
            _, new = load_checkpoint(target / 'models/iter_0002.pt')
            for key in ('state_dict', 'optimizer', 'rng_state'):
                fixtures.equal_tree(self, old[key], new[key])
            for name in ['data/iter_0002.npz', 'records/iter_0002.jsonl', 'validation/bank.json', 'metrics.jsonl']:
                self.assertEqual(file_sha(source / name), file_sha(target / name))
            self.assertEqual(report['elo_pairs_preserved'], 1)
            self.assertEqual(report['pending_batch'], pending['id'])
            state = json.loads((target / 'elo' / ladder.pool / 'state.json').read_text())
            self.assertEqual(state['matches'], ladder.state['matches'])
            for info in state['models'].values():
                self.assertTrue(Path(info['path']).is_relative_to(target))
            for name, sha in original.items():
                self.assertEqual(file_sha(source / name), sha)


if __name__ == '__main__':
    unittest.main()
