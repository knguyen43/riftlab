import copy
import json
from pathlib import Path
import random
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

from scripts.farm_io import atomic_json
from scripts.fresh_learning import controller_hashes, scheduled_holdouts, verify_profile, optimize, initialize
from scripts.selfplay_budget import controller_hashes as selfplay_hashes
from scripts.search_budget import controller_hashes as search_hashes
from scripts.evaluation_cache import QuickChecks
from riftlab_stable.validation import holdout_seeds
from riftlab_adaptive.runtime import Settings
from riftlab_stable.runtime import Settings as BaseSettings


def profile():
    return {'training': {'seed': 1203, 'games': 128, 'train_steps': 256, 'simulations': 32,
                         'evaluate_simulations': 32, 'replay_iterations': 3},
            'provenance': {'stability': {'settings': {'holdout_games': 3}}},
            'initialization': {'search_budget_continuation': {'selfplay_simulations': 32,
                'evaluation_simulations': 32, 'controller_sources': search_hashes()},
              'selfplay_budget_continuation': {'source_iteration': 891, 'controller_sources': selfplay_hashes(),
                'game_budgets': [{'from_iteration': 1, 'games': 16}, {'from_iteration': 892, 'games': 128}]},
              'fresh_learning_continuation': {'source_iteration': 894, 'train_steps': 256,
                'fresh_validation_games': 24, 'controller_sources': controller_hashes()}}}


class FreshLearningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def test_historical_reservations_preserved_and_24_current_games_never_train(self):
        from riftlab_stable.validation import split_replay
        config = profile()
        with tempfile.TemporaryDirectory() as directory, scheduled_holdouts(config):
            run = Path(directory); (run/'data').mkdir(); (run/'records').mkdir()
            rows, expected = [], set()
            for iteration, count in [(893, 3), (894, 3), (895, 24)]:
                expected.update(holdout_seeds(1203, iteration, 128, count))
                records = []
                for i in range(128):
                    seed = 1203+iteration*1_000_000+i
                    records.append({'seed': seed, 'status': 'completed', 'trace': [0]}); rows.append({'seed': seed})
                (run/f'data/iter_{iteration:04d}.npz').touch()
                (run/f'records/iter_{iteration:04d}.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records))
            train, validation = split_replay({'run': run, 'iteration': 895, 'source_iteration': 359,
                                               'training': config['training']}, rows, 3)
            self.assertEqual(len(train), 354)
            self.assertEqual(len([g for g in validation if g['iteration'] == 895]), 24)
            self.assertEqual({g['seed'] for g in validation}, expected)
            self.assertFalse({g['seed'] for g in train} & expected)
        self.assertEqual(len(holdout_seeds(1203, 895, 128, 3)), 3)

    def test_fresh_improvement_selects_prefix_but_historical_regression_is_rejected(self):
        from riftlab_adaptive import runtime
        fresh = [{'seed': i, 'iteration': 895, 'rows': [{'value': [1, 0]}]} for i in range(24)]
        history = [{'seed': 100+i, 'iteration': 894, 'rows': []} for i in range(24)]
        train = [{'seed': 999, 'iteration': 895, 'rows': [{'value': [1, 0]}]}]
        for fail_history in [False, True]:
            with self.subTest(fail_history=fail_history), tempfile.TemporaryDirectory() as directory:
                run = Path(directory); atomic_json(run/'config.json', profile())
                model = torch.nn.Linear(1, 1, bias=False)
                with torch.no_grad(): model.weight.zero_()
                optimizer = torch.optim.AdamW(model.parameters())
                optimizer.state[model.weight] = {'step': torch.tensor(0.)}
                def measured(model, groups, epsilon):
                    step = float(model.weight.item())
                    if groups is history:
                        nll = .5+step*(.03 if fail_history else .00001)
                    else:
                        nll = .5- .001*min(step, 4) + .001*max(0, step-4)
                    return {'nll': nll, 'policy_ce': .5, 'selection_joint': nll+.5}
                def accelerated(model, optimizer, rows, *, steps, batch_size, rng, deadline):
                    rng.integers(0, 100, size=steps)
                    with torch.no_grad(): model.weight.add_(steps)
                    optimizer.state[model.weight]['step'].add_(steps)
                    return {'steps': steps, 'policy_loss': 1., 'value_loss': 1., 'total_loss': 2.,
                            'gradient_norm': 1., 'backend': 'fixture', 'device': 'cpu'}
                rng = np.random.default_rng(8); expected = np.random.default_rng(8)
                expected.integers(0, 100, size=256)
                ctx = {'run': run, 'iteration': 895, 'source_iteration': 359,
                       'training': profile()['training'], 'provenance': profile()['provenance']}
                with patch.object(runtime, 'BASE', BaseSettings(value_smoothing=0)), \
                     patch.object(runtime, 'SETTINGS', Settings()), patch.object(runtime, 'CONTEXT', ctx), \
                     patch('riftlab_stable.validation.split_replay', return_value=(train, fresh)), \
                     patch('riftlab_canonical.validation.load_bank', return_value=(history, {})), \
                     patch('riftlab_canonical.validation.update_bank'), \
                     patch('riftlab_selection.training.metrics', side_effect=measured), \
                     patch('riftlab_accel.training.optimize', side_effect=accelerated):
                    result = optimize(model, optimizer, [], steps=256, batch_size=64, rng=rng)
                selected = 0 if fail_history else 4
                self.assertEqual(result['steps'], 256); self.assertEqual(result['accepted_steps'], selected)
                self.assertEqual(model.weight.item(), selected)
                self.assertEqual(optimizer.state[model.weight]['step'].item(), selected)
                self.assertEqual(rng.bit_generator.state, expected.bit_generator.state)

    def test_actual_cpu_optimizer_preserves_model_adam_alignment(self):
        from riftlab_canonical.network import make_network
        from riftlab_accel import runtime as accel
        from riftlab_adaptive import runtime
        def group(seed, iteration):
            rows = []
            for i in range(4):
                x = np.zeros(10240, np.float32); x[0] = i % 2; x[8193] = 1
                rows.append({'x': x, 'legal': [0, 1], 'policy': np.array([.8, .2], np.float32),
                             'value': np.array([1., 0.], np.float32)})
            return {'seed': seed, 'iteration': iteration, 'rows': rows}
        train = [group(1000+i, 895) for i in range(2)]
        fresh = [group(i, 895) for i in range(24)]
        history = [group(2000+i, 894) for i in range(24)]
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory); atomic_json(run/'config.json', profile())
            model = make_network(hidden=8, blocks=0, seed=3)
            optimizer = torch.optim.AdamW(model.parameters(), lr=.001)
            ctx = {'run': run, 'iteration': 895, 'source_iteration': 359,
                   'training': profile()['training'], 'provenance': profile()['provenance']}
            with patch.object(runtime, 'BASE', BaseSettings(value_smoothing=0)), \
                 patch.object(runtime, 'SETTINGS', Settings()), patch.object(runtime, 'CONTEXT', ctx), \
                 patch.object(accel, '_EXECUTION', accel.execution_settings('cpu')), \
                 patch('riftlab_stable.validation.split_replay', return_value=(train, fresh)), \
                 patch('riftlab_canonical.validation.load_bank', return_value=(history, {})), \
                 patch('riftlab_canonical.validation.update_bank'):
                result = optimize(model, optimizer, [], steps=256, batch_size=4, rng=np.random.default_rng(7))
            self.assertEqual(result['steps'], 256); self.assertGreater(result['accepted_steps'], 0)
            self.assertEqual({int(s['step']) for s in optimizer.state.values()}, {result['accepted_steps']})
            self.assertLess(result['validation']['retained']['nll'], result['validation']['before']['nll'])


class CacheTests(unittest.TestCase):
    def test_reuse_has_zero_new_scores_and_restores_declared_budgets(self):
        calls = []
        def evaluate(factory, evaluator, *, pairs, seed, **kwargs):
            calls.append(pairs)
            records = [{'status': 'completed', 'seed': seed+i//2, 'network_seat': i % 2,
                        'outcome': [1, 0]} for i in range(2*pairs)]
            return {'planned_games': 2*pairs, 'attempted_games': 2*pairs, 'completed_games': 2*pairs,
                    'scored_games': 2*pairs, 'complete_seed_pairs': pairs, 'wins': pairs,
                    'losses': pairs, 'draws': 0, 'score_rate': .5 if pairs else None,
                    'failed_games': 0, 'aborted_games': 0, 'truncated_games': 0, 'records': records}
        class Factory: pass
        model = torch.nn.Linear(1, 1); model.config = {'fixture': 1}
        evaluator = SimpleNamespace(model=model)
        cfg = SimpleNamespace(evaluate_games=2, evaluate_previous_games=8, iterations=10)
        args = dict(pairs=1, seed=1, simulations=32, max_decisions=1600)
        with tempfile.TemporaryDirectory() as directory:
            checks = QuickChecks(directory, {'provenance': {'engine': 1}}, evaluate)
            with checks.iteration(cfg):
                first = checks(Factory, evaluator, **args)
            self.assertEqual(first['new_games'], 2)
            with checks.iteration(cfg):
                reused = checks(Factory, evaluator, **args)
                self.assertEqual(cfg.evaluate_games, 0)
            self.assertEqual(cfg.evaluate_games, 2)
            self.assertTrue(reused['skipped']); self.assertEqual(reused['scored_games'], 0)
            self.assertEqual(reused['attempted_games'], 0); self.assertEqual(reused['new_games'], 0)
            self.assertEqual(reused['reused_result']['scored_games'], 2)
            with checks.iteration(cfg):
                same = checks(Factory, evaluator, opponent=evaluator, **{**args, 'pairs': 4})
                self.assertEqual(cfg.evaluate_previous_games, 0)
            self.assertEqual(cfg.evaluate_previous_games, 8)
            self.assertEqual(same['skip_reason'], 'identical_weights')
            self.assertIsNone(same['score_rate']); self.assertEqual(same['scored_games'], 0)
            with checks.iteration(cfg):
                checks(Factory, evaluator, **{**args, 'simulations': 16})
                checks(Factory, evaluator, **{**args, 'seed': 2})
                with torch.no_grad(): model.weight.add_(1)
                checks(Factory, evaluator, **args)
            self.assertEqual([n for n in calls if n], [1, 1, 1, 1])
            with self.assertRaisesRegex(ValueError, 'intentional'), checks.iteration(cfg):
                checks(Factory, evaluator, **args)
                raise ValueError('intentional')
            self.assertEqual((cfg.evaluate_games, cfg.evaluate_previous_games), (2, 8))

    def test_farm_commits_with_zero_new_evaluation_games_and_resumes_declared_config(self):
        from riftbound_zero.train import TrainingConfig, evaluate
        from riftlab_canonical.network import make_network, save_checkpoint, load_checkpoint, Evaluator
        from riftlab_canonical.data import read_shard, write_shard
        from riftlab_farm.pool import model_hash
        from riftlab_farm import train as farm
        class Game:
            pass
        cfg = TrainingConfig(games=128, train_steps=256, simulations=32, evaluate_games=2,
                             evaluate_previous_games=8, evaluate_simulations=32, iterations=3, hidden=8, blocks=0)
        config = {'format': 'riftbound-zero-reference-run', 'version': 1, 'training': cfg.identity(),
                  'provenance': {'fixture': 1}, 'initialization': {'fixture': 1}}
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory); atomic_json(run/'config.json', config)
            model = make_network(hidden=8, blocks=0, seed=3)
            save_checkpoint(run/'models/iter_0002.pt', model, provenance=config['provenance'], iteration=2)
            checks = QuickChecks(run, config, evaluate)
            settings = {'pairs': 1, 'seed': cfg.seed+9_000_000_000, 'simulations': 32, 'max_decisions': cfg.max_decisions,
                        'game_config': {}, 'factory': Game.__module__+'.'+Game.__qualname__}
            result = {'planned_games': 2, 'attempted_games': 2, 'completed_games': 2, 'scored_games': 2,
                      'complete_seed_pairs': 1, 'wins': 1, 'losses': 1, 'draws': 0, 'score_rate': .5,
                      'failed_games': 0, 'aborted_games': 0, 'truncated_games': 0,
                      'records': [{'seed': settings['seed'], 'status': 'completed', 'network_seat': i,
                                   'outcome': [1, 0]} for i in range(2)]}
            checks.put(Game, checks.identity(model_hash(model), None, settings), result, 'fixture.json')
            row = {'x': np.zeros(10240, np.float32), 'legal': [0], 'policy': np.array([1.], np.float32),
                   'value': np.array([1., 0.], np.float32), 'player': 0}
            class Pool:
                workers = 16; threads = 1; broker = None; stats = {}
                def jobs(self, *args): return list(range(128))
                def collect(self, jobs, callback):
                    for i in jobs:
                        yield {'seed': i, 'status': 'completed', 'decisions': 1, 'outcome': [1, 0],
                               'seconds': 0., 'trace': [{'player': 0, 'action': 0, 'chance': []}], 'samples': [row]}
            with patch.object(farm, 'provenance_for', return_value=config['provenance']), \
                 patch.object(farm, 'resolve_initialization', return_value=config['initialization']), \
                 patch.object(farm, 'load_checkpoint', load_checkpoint), patch.object(farm, 'save_checkpoint', save_checkpoint), \
                 patch.object(farm, 'read_shard', read_shard), patch.object(farm, 'write_shard', write_shard), \
                 patch.object(farm, 'Evaluator', Evaluator), patch.object(farm, 'evaluate', checks), \
                 patch.object(farm, 'optimize', return_value={'steps': 256, 'accepted_steps': 0}), \
                 checks.iteration(cfg):
                summary = farm.train_run(run, cfg, pool=Pool(), engine_module=SimpleNamespace(__name__='fixture', Game=Game),
                                         game_config={}, progress=lambda *a, **kw: None)
            self.assertEqual(summary['status'], 'complete'); self.assertEqual(summary['latest_iteration'], 3)
            metric = summary['metrics'][-1]
            self.assertTrue(metric['evaluation_random']['skipped'])
            self.assertTrue(metric['evaluation_previous']['skipped'])
            self.assertEqual(metric['evaluation_random']['scored_games'], 0)
            self.assertEqual(metric['evaluation_previous']['attempted_games'], 0)
            self.assertEqual((cfg.evaluate_games, cfg.evaluate_previous_games), (2, 8))
            self.assertEqual(json.loads((run/'config.json').read_text()), config)


class MigrationTests(unittest.TestCase):
    def test_checkpoint_adam_rng_replay_and_elo_survive_fresh_continuation(self):
        from tests import test_value_objective as fixtures
        from riftlab_canonical.network import make_network, save_checkpoint, load_checkpoint
        from riftlab_canonical.data import write_shard
        from riftlab_canonical.validation import store_game
        from riftlab_stable.champion import publish
        from scripts.elo_ladder import Ladder, file_sha
        from scripts.evaluate_strength import input_model
        from scripts.track_elo import make_batch
        from tests.test_elo import pair
        fixture = fixtures.ValueObjectiveTests(); config = fixture.config()
        cfg, p = config['training'], config['provenance']; cfg.update(simulations=32, evaluate_simulations=32)
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory)/'old', Path(directory)/'new'
            source.mkdir(); (source/'records').mkdir(); rows, records, groups = [], [], []
            for seed in [cfg['seed']+2_000_000+i for i in range(2)]:
                samples, record = fixture.game(seed, p['game_config'])
                rows.extend(samples); records.append(record); groups.append({'seed': seed, 'iteration': 2, 'rows': samples})
            (source/'records/iter_0002.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records))
            write_shard(source/'data/iter_0002.npz', rows, p)
            reserved = next(iter(holdout_seeds(cfg['seed'], 2, 2, 1)))
            i = next(i for i,g in enumerate(groups) if g['seed'] == reserved)
            item = store_game(source, groups[i], records[i], p, 'selfplay')
            atomic_json(source/'canonical-bootstrap.json', {'seeds': []})
            atomic_json(source/'validation/bank.json', {'version': 2, 'origin': 1, 'provenance': p,
                        'games': [item], 'seen': [reserved]})
            init = {'source_iteration': 1, 'reference_iteration': 1, 'validation_origin_iteration': 1,
                    'optimizer_steps': 1, 'bootstrap_sha256': file_sha(source/'canonical-bootstrap.json'),
                    'search_budget_continuation': {'selfplay_simulations': 32, 'evaluation_simulations': 32,
                        'controller_sources': search_hashes()},
                    'selfplay_budget_continuation': {'source_iteration': 1, 'controller_sources': selfplay_hashes(),
                        'game_budgets': [{'from_iteration': 1, 'games': 2}]}}
            config.update(format='riftbound-zero-reference-run', version=1, initialization=init)
            metric = {'iteration': 2, 'training': {'accepted_steps': 0, 'steps': 2}}
            atomic_json(source/'config.json', config)
            atomic_json(source/'summary.json', {'status': 'complete', 'latest_iteration': 2, 'metrics': [metric],
                        'provenance': p, 'initialization': init, 'latest_checkpoint': 'models/iter_0002.pt'})
            (source/'metrics.jsonl').write_text(json.dumps(metric)+'\n')
            model = make_network(hidden=8, blocks=0, seed=4)
            optimizer = torch.optim.AdamW(model.parameters(), lr=cfg['learning_rate'])
            sum(v.square().sum() for v in model.parameters()).backward(); optimizer.step()
            rng = {'python': random.Random(4).getstate(), 'numpy': np.random.default_rng(4).bit_generator.state,
                   'torch': torch.get_rng_state()}
            for i in (1, 2):
                save_checkpoint(source/f'models/iter_{i:04d}.pt', model, provenance=p, iteration=i, optimizer=optimizer, rng_state=rng)
            publish(source, 1, {'kind': 'fixture'})
            candidate = input_model(source/'models/iter_0002.pt'); opponent = input_model(source/'models/iter_0001.pt')
            ladder = Ladder(source, candidate, 32); ladder.add_pair(pair(30), candidate, None)
            pending = make_batch(ladder, candidate, [opponent], 4, random_pairs=4)
            original = {str(f.relative_to(source)): file_sha(f) for f in source.rglob('*') if f.is_file() and f.name != '.train.lock'}
            report = initialize(source, target); changed = json.loads((target/'config.json').read_text()); verify_profile(changed)
            self.assertEqual(changed['training'], {**cfg, 'games': 128, 'train_steps': 256})
            self.assertEqual(changed['provenance'], p)
            _, before = load_checkpoint(source/'models/iter_0002.pt'); _, after = load_checkpoint(target/'models/iter_0002.pt')
            for key in ['state_dict', 'optimizer', 'rng_state']: fixtures.equal_tree(self, before[key], after[key])
            for name in ['data/iter_0002.npz', 'records/iter_0002.jsonl', 'validation/bank.json', 'metrics.jsonl']:
                self.assertEqual(file_sha(source/name), file_sha(target/name))
            self.assertEqual(report['elo_pairs_preserved'], 1)
            state = json.loads((target/'elo'/ladder.pool/'state.json').read_text())
            self.assertEqual(state['pending_batch'], pending['id']); self.assertEqual(state['matches'], ladder.state['matches'])
            self.assertTrue((target/'fresh-ready.json').exists()); self.assertFalse((target/'selfplay-ready.json').exists())
            for name, sha in original.items(): self.assertEqual(file_sha(source/name), sha)


if __name__ == '__main__':
    unittest.main()
