"""Skip identical-model comparisons and memoize deterministic quick checks."""
from contextlib import contextmanager
import copy
import hashlib
import importlib
import json
from pathlib import Path

from scripts.farm_io import atomic_json
from riftlab_farm.pool import model_hash


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def validate_result(factory, result, settings, *, replay=False):
    """Only complete, consistent evaluations may supply a cached reference."""
    pairs, seed = settings['pairs'], settings['seed']
    records = result.get('records', [])
    if result.get('skipped') or len(records) != 2*pairs:
        raise ValueError('Incomplete quick evaluation')
    scores = []
    for index, record in enumerate(records):
        if (record['status'] != 'completed' or record['seed'] != seed+index//2
                or record['network_seat'] != index % 2):
            raise ValueError('Quick-evaluation seed/seat/status differs')
        outcome = record['outcome']
        if len(outcome) != 2 or any(v not in (0., .5, 1.) for v in outcome) or sum(outcome) != 1:
            raise ValueError('Invalid quick-evaluation outcome')
        scores.append(outcome[index % 2])
        if replay:
            game = factory(seed=record['seed'], config=settings['game_config'])
            for step in record['trace']:
                if game.over or game.to_move != step['player'] or step['action'] not in game.legal():
                    raise ValueError('Invalid cached evaluation replay')
                if list(game.step(step['action'])) != step['chance']:
                    raise ValueError('Cached evaluation chance differs')
            if not game.over or list(game.result()) != outcome or game.aborted or game.deferred:
                raise ValueError('Cached evaluation terminal differs')
    expected = {'attempted_games': 2*pairs, 'completed_games': 2*pairs, 'scored_games': 2*pairs,
                'complete_seed_pairs': pairs, 'wins': sum(v > .5 for v in scores),
                'losses': sum(v < .5 for v in scores), 'draws': sum(v == .5 for v in scores)}
    if any(result.get(key) != value for key, value in expected.items()):
        raise ValueError('Cached evaluation totals differ')
    if pairs and result.get('score_rate') != sum(scores)/len(scores):
        raise ValueError('Cached evaluation score differs')
    if any(result.get(key, 0) for key in ['failed_games', 'aborted_games', 'truncated_games']):
        raise ValueError('Unsuccessful evaluations are not cacheable')


class QuickChecks:
    def __init__(self, run, config, evaluate):
        self.run, self.config, self.evaluate = Path(run), config, evaluate
        self.folder = self.run/'quick-eval-cache'
        self.cfg = None

    @contextmanager
    def iteration(self, cfg):
        """Saved config declares budgets; skipped checks have zero actual games.

        Farm completion compares actual games with this per-iteration budget.
        Restore the declared budgets before the next strict resume/config check.
        """
        if self.cfg is not None:
            raise RuntimeError('Nested quick-check iterations')
        saved = cfg.evaluate_games, cfg.evaluate_previous_games
        self.cfg = cfg
        try:
            yield
        finally:
            cfg.evaluate_games, cfg.evaluate_previous_games = saved
            self.cfg = None

    def identity(self, candidate, opponent, settings):
        return {'version': 1, 'provenance': self.config['provenance'],
                'candidate_weights': candidate, 'opponent_weights': opponent,
                'settings': settings}

    def put(self, factory, identity, result, source, *, replay=False):
        validate_result(factory, result, identity['settings'], replay=replay)
        self.folder.mkdir(exist_ok=True)
        value = {'identity': identity, 'result': result, 'result_sha256': digest(result), 'source': source}
        atomic_json(self.folder/(digest(identity)+'.json'), value)

    def get(self, identity):
        path = self.folder/(digest(identity)+'.json')
        if not path.exists():
            return None
        try:
            value = json.loads(path.read_text())
            if value['identity'] != identity or value['result_sha256'] != digest(value['result']):
                return None
            return value
        except (ValueError, KeyError, TypeError):
            return None

    def __call__(self, factory, evaluator, *, pairs, seed, simulations, max_decisions,
                 game_config=None, opponent=None, deadline=None):
        if self.cfg is None:
            raise RuntimeError('Quick checks require an active iteration budget')
        settings = {'pairs': pairs, 'seed': seed, 'simulations': simulations,
                    'max_decisions': max_decisions, 'game_config': game_config or {},
                    'factory': factory.__module__+'.'+factory.__qualname__}
        candidate = model_hash(evaluator.model)
        other = model_hash(opponent.model) if opponent is not None else None
        identity = self.identity(candidate, other, settings)
        cached = self.get(identity)
        if cached:
            try:
                validate_result(factory, cached['result'], settings)
            except (ValueError, KeyError, TypeError):
                cached = None
        same = other == candidate
        kwargs = dict(seed=seed, simulations=simulations, max_decisions=max_decisions,
                      game_config=game_config, opponent=opponent, deadline=deadline)
        if pairs and (same or cached):
            if opponent is None:
                self.cfg.evaluate_games = 0
            else:
                self.cfg.evaluate_previous_games = 0
            # Run the ordinary zero-pair result constructor: no invented scores,
            # played games or traces. A reference is shown separately in the UI.
            result = self.evaluate(factory, evaluator, pairs=0, **kwargs)
            result.update(skipped=True, skip_reason='identical_weights' if same else 'cached_identical_inputs',
                          requested_games=2*pairs, new_games=0)
            if cached:
                result['reused_from'] = cached['source']
                result['reused_result'] = {k:v for k,v in cached['result'].items() if k not in ['records', 'confidence95']}
            return result
        result = self.evaluate(factory, evaluator, pairs=pairs, **kwargs)
        result['new_games'] = result['attempted_games']
        if pairs and result['completed_games'] == 2*pairs and result['scored_games'] == 2*pairs:
            iteration = self.cfg.iterations
            label = 'previous' if opponent is not None else 'random'
            self.put(factory, identity, copy.deepcopy(result), f'eval/iter_{iteration:04d}-{label}.json')
        return result


def seed_latest(run, config, iteration):
    """Reuse the source's last real random check after replaying its traces."""
    from scripts.checkpoint_io import load_checkpoint
    from riftbound_zero.train import evaluate
    run = Path(run); factory = importlib.import_module(config['provenance']['engine_module']).Game
    checks = QuickChecks(run, config, evaluate)
    model, _ = load_checkpoint(run/f'models/iter_{iteration:04d}.pt', provenance=config['provenance'])
    cfg = config['training']
    if not cfg['evaluate_games']:
        return {'seeded': False, 'reason': 'zero random budget'}
    path = run/f'eval/iter_{iteration:04d}-random.json'
    result = json.loads(path.read_text())
    if result.get('skipped'):
        return {'seeded': False, 'reason': 'latest quick check was skipped'}
    settings = {'pairs': cfg['evaluate_games']//2, 'seed': cfg['seed']+9_000_000_000,
                'simulations': cfg['evaluate_simulations'], 'max_decisions': cfg['max_decisions'],
                'game_config': config['provenance']['game_config'],
                'factory': factory.__module__+'.'+factory.__qualname__}
    if not settings['pairs']:
        return {'seeded': False, 'reason': 'zero random budget'}
    identity = checks.identity(model_hash(model), None, settings)
    checks.put(factory, identity, result, str(path.relative_to(run)).replace('\\','/'), replay=True)
    return {'seeded': True, 'source': str(path.relative_to(run)), 'key': digest(identity)}
