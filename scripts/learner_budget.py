"""Change the learner's game budget without changing historical reservations."""
from contextlib import contextmanager, ExitStack
import copy
import hashlib
import json
from pathlib import Path

from scripts.farm_io import atomic_json
from scripts.learner_training import verify_profile as verify_learner, optimize
from scripts.selfplay_budget import games_at

ROOT = Path(__file__).resolve().parents[1]
CONTROLLERS = ('scripts/learner_budget.py', 'scripts/train_learner_budget.py')


def controller_hashes():
    return {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in CONTROLLERS}


def counts_for(config):
    init = config['initialization']
    if 'learner_budget_continuation' in init:
        return copy.deepcopy(init['learner_budget_continuation']['holdout_counts'])
    fresh = init['fresh_learning_continuation']
    return [{'from_iteration': 1, 'count': config['provenance']['stability']['settings']['holdout_games']},
            {'from_iteration': fresh['source_iteration']+1, 'count': fresh['fresh_validation_games']}]


def count_at(schedule, iteration):
    previous, result = 0, None
    for entry in schedule:
        start, count = entry['from_iteration'], entry['count']
        if type(start) is not int or start <= previous or type(count) is not int or count < 1:
            raise ValueError('Invalid historical holdout-count schedule')
        previous = start
        if iteration >= start:
            result = count
    if not schedule or schedule[0]['from_iteration'] != 1 or result is None:
        raise ValueError('Holdout schedule must cover every iteration')
    return result


def verify_profile(config):
    verify_learner(config)
    settings = config['initialization']['learner_budget_continuation']
    if settings['controller_sources'] != controller_hashes():
        raise ValueError('Learner-budget controller changed; preserve its pinned source')
    budgets = config['initialization']['selfplay_budget_continuation']['game_budgets']
    counts = settings['holdout_counts']
    for start in {e['from_iteration'] for e in budgets+counts}:
        if not 0 < count_at(counts, start) < games_at(budgets, start):
            raise ValueError('A historical reservation leaves no training games')
    if (settings['games'] != config['training']['games'] or
            settings['fresh_validation_games'] != config['initialization']['fresh_learning_continuation']['fresh_validation_games'] or
            count_at(counts, settings['source_iteration']+1) != settings['fresh_validation_games']):
        raise ValueError('Learner game/validation budget differs from its schedule')
    return settings


@contextmanager
def scheduled_holdouts(config):
    import riftlab_stable.validation as stable
    import riftlab_adaptive.validation as adaptive
    import riftlab_canonical.validation as canonical
    settings = verify_profile(config)
    budgets = config['initialization']['selfplay_budget_continuation']['game_budgets']
    original = stable.holdout_seeds
    base_count = config['provenance']['stability']['settings']['holdout_games']

    def reserved(seed, iteration, games, count):
        if (seed != config['training']['seed'] or games != config['training']['games'] or count != base_count):
            raise ValueError('Reservation request differs from the learner budget')
        return original(seed, iteration, games_at(budgets, iteration), count_at(settings['holdout_counts'], iteration))

    saved = [(module, module.holdout_seeds) for module in (stable, adaptive, canonical)]
    try:
        for module, _ in saved:
            module.holdout_seeds = reserved
        yield
    finally:
        for module, function in saved:
            module.holdout_seeds = function


@contextmanager
def adapters(run, config):
    import riftlab_farm.train as farm
    from scripts.evaluation_cache import QuickChecks
    saved = farm.optimize, farm.evaluate
    checks = QuickChecks(run, config, farm.evaluate)
    with scheduled_holdouts(config):
        farm.optimize, farm.evaluate = optimize, checks
        try:
            yield checks
        finally:
            farm.optimize, farm.evaluate = saved


def changed_config(config, latest, *, games, validation_games):
    verify_learner(config)
    if not 0 < validation_games < games:
        raise ValueError('Validation must leave training games')
    result = copy.deepcopy(config)
    counts = counts_for(config)
    counts.append({'from_iteration': latest+1, 'count': validation_games})
    budget = result['initialization']['selfplay_budget_continuation']
    budget['game_budgets'].append({'from_iteration': latest+1, 'games': games})
    budget.update(source_iteration=latest, selfplay_games=games)
    result['training']['games'] = games
    fresh = result['initialization']['fresh_learning_continuation']
    fresh['fresh_validation_games'] = validation_games
    fresh['selection'] = 'Diagnostics only; all finite updates are applied.'
    fresh['unchanged'] = 'Simulations, root noise, temperature, optimizer steps/state and Elo protocol.'
    result['initialization']['learner_budget_continuation'] = {
        'source_iteration': latest, 'games': games, 'fresh_validation_games': validation_games,
        'training_games': games-validation_games, 'holdout_counts': counts,
        'controller_sources': controller_hashes(),
        'history': 'Every earlier iteration keeps its original game budget and reserved seeds.'}
    verify_profile(result)
    return result


def configure(run, *, games=32, validation_games=6):
    """Edit only recipe metadata at a saved boundary; leave all weights/data intact."""
    from scripts.train_headless import run_lock
    from scripts.elo_ladder import file_sha, now
    from scripts.fresh_learning import scheduled_holdouts as old_holdouts
    from riftlab_stable import validation as stable
    from scripts.search_budget import copy_verified
    run = Path(run).resolve()
    with ExitStack() as locks:
        locks.enter_context(run_lock(run.parent/('.'+run.name+'-launcher')))
        locks.enter_context(run_lock(run))
        old = json.loads((run/'config.json').read_text())
        if 'learner_budget_continuation' in old['initialization']:
            settings = verify_profile(old)
            if (settings['games'], settings['fresh_validation_games']) != (games, validation_games):
                raise ValueError('This continuation already has another budget')
            if not (run/'learner-budget-ready.json').exists() or (run/'learner-ready.json').exists():
                raise ValueError('Incomplete learner-budget transition')
            return settings
        summary = json.loads((run/'summary.json').read_text())
        if summary['status'] != 'complete':
            raise ValueError('Wait for a complete committed boundary before changing budgets')
        latest = summary['latest_iteration']
        checkpoint = run/f'models/iter_{latest:04d}.pt'
        checkpoint_sha = file_sha(checkpoint)
        config = changed_config(old, latest, games=games, validation_games=validation_games)
        # Comparing every prior seed set also protects reservations no longer
        # present in the short replay window or rotating validation bank.
        with old_holdouts(old):
            previous = {i: stable.holdout_seeds(old['training']['seed'], i, old['training']['games'],
                old['provenance']['stability']['settings']['holdout_games']) for i in range(1, latest+1)}
        with scheduled_holdouts(config):
            for i, seeds in previous.items():
                if seeds != stable.holdout_seeds(config['training']['seed'], i, games,
                        config['provenance']['stability']['settings']['holdout_games']):
                    raise ValueError(f'Historical validation reservation changed at {i}')
        archive = run/'budget-change'/f'iter_{latest:04d}'
        archive.mkdir(parents=True, exist_ok=True)
        originals = {name: json.loads((run/name).read_text()) for name in
                     ('config.json', 'farm-init.json', 'summary.json', 'learner-ready.json')}
        for name, value in originals.items():
            atomic_json(archive/name, value)
        for name, expected in controller_hashes().items():
            target = run/'controller-sources'/name
            if target.exists():
                if file_sha(target) != expected:
                    raise ValueError('Archived budget controller differs')
            else:
                copy_verified(ROOT/name, target)
        updated_summary = copy.deepcopy(summary)
        updated_summary['initialization'] = config['initialization']
        report = {'status': 'passed', 'at': now(), 'source_iteration': latest,
                  'checkpoint_sha256': checkpoint_sha, 'historical_iterations_checked': latest,
                  'training_before': old['training'], 'training_after': config['training'],
                  'settings': config['initialization']['learner_budget_continuation'],
                  'unchanged': 'Neural weights, Adam/RNG, replay files, validation files, inference provenance and Elo.'}
        try:
            atomic_json(run/'config.json', config)
            atomic_json(run/'farm-init.json', config['initialization'])
            atomic_json(run/'summary.json', updated_summary)
            atomic_json(run/'learner-budget-ready.json', report)
            # The old launcher would use the new holdout count on old games.
            # Its existing readiness check must therefore refuse this run.
            (run/'learner-ready.json').unlink()
            if file_sha(checkpoint) != checkpoint_sha:
                raise ValueError('Checkpoint changed during the metadata transition')
            atomic_json(archive/'report.json', report)
        except BaseException:
            for name, value in originals.items():
                atomic_json(run/name, value)
            (run/'learner-budget-ready.json').unlink(missing_ok=True)
            raise
        return report['settings']
