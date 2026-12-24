"""Fresh-game prefix selection, historical guards, and versioned reservation counts."""
from contextlib import contextmanager, ExitStack
import copy
import hashlib
import json
from pathlib import Path
import time

from scripts.farm_io import atomic_json
from scripts.selfplay_budget import initialize as initialize_selfplay, games_at, verify_profile as verify_selfplay
from scripts.search_budget import copy_verified

ROOT = Path(__file__).resolve().parents[1]
CONTROLLERS = ('scripts/fresh_learning.py', 'scripts/evaluation_cache.py', 'scripts/train_fresh.py')


def controller_hashes():
    return {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in CONTROLLERS}


def verify_profile(config):
    verify_selfplay(config)
    settings = config['initialization']['fresh_learning_continuation']
    if settings['controller_sources'] != controller_hashes():
        raise ValueError('Fresh-learning controller changed; preserve its pinned source')
    if config['training']['train_steps'] != settings['train_steps']:
        raise ValueError('Optimizer step budget differs from the fresh-learning profile')
    if not 0 < settings['fresh_validation_games'] < config['training']['games']:
        raise ValueError('Fresh validation must leave training games')
    return settings


@contextmanager
def scheduled_holdouts(config):
    import riftlab_stable.validation as stable
    import riftlab_adaptive.validation as adaptive
    import riftlab_canonical.validation as canonical
    settings = verify_profile(config)
    original = stable.holdout_seeds
    old_count = config['provenance']['stability']['settings']['holdout_games']
    schedule = config['initialization']['selfplay_budget_continuation']['game_budgets']

    def reserved(seed, iteration, games, count):
        if seed != config['training']['seed'] or games != config['training']['games'] or count != old_count:
            raise ValueError('Reservation request differs from this training profile')
        effective = settings['fresh_validation_games'] if iteration > settings['source_iteration'] else old_count
        return original(seed, iteration, games_at(schedule, iteration), effective)

    saved = [(module, module.holdout_seeds) for module in (stable, adaptive, canonical)]
    try:
        for module, _ in saved:
            module.holdout_seeds = reserved
        yield
    finally:
        for module, function in saved:
            module.holdout_seeds = function


def optimize(model, optimizer, rows, *, steps, batch_size, rng, deadline=None):
    from riftlab_adaptive import runtime
    from riftlab_adaptive.training import snapshot, restore
    from riftlab_accel.training import optimize as accelerated
    from riftlab_stable.validation import split_replay, flatten
    from riftlab_canonical.validation import load_bank, update_bank
    from riftlab_selection.training import metrics
    settings, base, ctx = runtime.SETTINGS, runtime.BASE, runtime.CONTEXT
    if settings is None or base is None or ctx is None:
        raise RuntimeError('Missing fresh-learning training context')
    config = json.loads((ctx['run']/'config.json').read_text())
    profile = verify_profile(config)
    train, heldout = split_replay(ctx, rows, base.holdout_games)
    fresh = [group for group in heldout if group['iteration'] == ctx['iteration']]
    if len(fresh) != profile['fresh_validation_games']:
        raise ValueError('The full fresh validation set must complete before optimization')
    history, _ = load_bank(ctx['run'], ctx['provenance'], ctx['source_iteration'])
    if len(history) < settings.minimum_validation_games:
        raise ValueError('Insufficient historical regression-check games')
    if {g['seed'] for g in fresh} & {g['seed'] for g in train+history}:
        raise ValueError('Fresh validation overlaps training or historical guards')
    # Persist reservations for resume, but select on the current fresh games;
    # the pre-update bank remains a separate regression check.
    update_bank(ctx['run'], heldout, ctx['provenance'], ctx['source_iteration'],
                ctx['training'], base, settings.validation_games)
    before = metrics(model, fresh, base.value_smoothing)
    historical_before = metrics(model, history, base.value_smoothing)
    best, chosen = before, snapshot(model, optimizer)
    selected = done = 0; chunks = []; started = time.monotonic()
    training_rows = flatten(train)
    while done < steps:
        count = min(1 if done == 0 else done, steps-done)
        loss = accelerated(model, optimizer, training_rows, steps=count, batch_size=batch_size, rng=rng, deadline=deadline)
        done += loss['steps']
        if not loss['steps']:
            break
        current = metrics(model, fresh, base.value_smoothing)
        historical = metrics(model, history, base.value_smoothing)
        def passes(candidate, baseline):
            return (candidate['nll'] <= baseline['nll']+settings.value_tolerance
                    and candidate['policy_ce'] <= baseline['policy_ce']+settings.policy_tolerance)
        eligible = passes(current, before) and passes(historical, historical_before)
        chunks.append({'steps': done, 'metrics': current, 'historical': historical,
                       'eligible': eligible, 'loss': loss})
        if eligible and current['selection_joint'] < best['selection_joint']-settings.minimum_joint_improvement:
            selected, best, chosen = done, current, snapshot(model, optimizer)
        if loss['steps'] < count:
            break
    restore(model, optimizer, chosen)
    def average(key):
        return sum(x['loss'][key]*x['loss']['steps'] for x in chunks)/done if done else None
    return {'steps': done, 'accepted_steps': selected, 'accepted_update': selected > 0,
            'samples': len(training_rows), 'training_games': len(train), 'fresh_validation_games': len(fresh),
            'policy_loss': average('policy_loss'), 'value_loss': average('value_loss'),
            'total_loss': average('total_loss'), 'gradient_norm': average('gradient_norm'),
            'backend': chunks[-1]['loss']['backend'] if chunks else None,
            'device': chunks[-1]['loss']['device'] if chunks else None,
            'seconds': time.monotonic()-started, 'value_smoothing': base.value_smoothing,
            'learning_rate': optimizer.param_groups[0]['lr'],
            'validation': {'before': before, 'candidate': chunks[-1]['metrics'] if chunks else before,
                'retained': best, 'historical_before': historical_before, 'guard_enabled': True,
                'accepted': selected > 0, 'nll_tolerance': settings.value_tolerance,
                'policy_tolerance': settings.policy_tolerance, 'selected_steps': selected,
                'selection_objective': 'Current fresh whole-game hard-value CE + policy CE; historical component guards',
                'checked_prefixes': [{k:v for k,v in x.items() if k != 'loss'} for x in chunks],
                'split': '24 current fresh games; original historical reservations preserved; matching model/Adam rollback'}}


def initialize(source, target):
    from scripts.train_headless import run_lock
    from scripts.elo_ladder import ladder_lock, file_sha, now
    from scripts.evaluation_cache import seed_latest
    source, target = Path(source).resolve(), Path(target).resolve()
    old = json.loads((source/'config.json').read_text()); verify_selfplay(old)
    if 'fresh_learning_continuation' in old['initialization']:
        raise ValueError('Use resume for an existing fresh-learning run')
    base = initialize_selfplay(source, target, games=128, elo_pairs=4, workers=16)
    with ExitStack() as locks:
        for run in (source.parent/('.'+source.name+'-launcher'), source, target):
            locks.enter_context(run_lock(run))
        locks.enter_context(ladder_lock(source)); locks.enter_context(ladder_lock(target))
        latest = base['source_iteration']
        summary = json.loads((source/'summary.json').read_text())
        if summary['status'] != 'complete' or summary['latest_iteration'] != latest:
            raise ValueError('Source changed while preparing fresh learning')
        config = json.loads((target/'config.json').read_text())
        settings = {'source_iteration': latest, 'train_steps': 256, 'fresh_validation_games': 24,
                    'historical_holdout_games': old['provenance']['stability']['settings']['holdout_games'],
                    'historical_bank_games': old['provenance']['adaptive']['settings']['validation_games'],
                    'controller_sources': controller_hashes(),
                    'selection': 'Current fresh games choose prefixes; original component limits also guard the prior bank.',
                    'evaluations': 'Declared quick-check counts are maxima; skipped checks have zero attempted/scored games.',
                    'unchanged': '128 self-play games, 32 simulations, root noise .1, temperature, Adam state and Elo schedule.'}
        config['training']['train_steps'] = 256
        config['initialization']['fresh_learning_continuation'] = settings
        for name in CONTROLLERS:
            copy_verified(ROOT/name, target/'controller-sources'/name)
        verify_profile(config)
        initialized = json.loads((target/'summary.json').read_text())
        initialized['initialization'] = config['initialization']
        atomic_json(target/'config.json', config)
        atomic_json(target/'farm-init.json', config['initialization'])
        atomic_json(target/'summary.json', initialized)
        cache = seed_latest(target, config, latest)
        (target/'migration.json').rename(target/'migration-selfplay-base.json')
        report = {'status': 'passed', 'created': now(), 'source': str(source), 'target': str(target),
                  'source_iteration': latest, 'settings': settings, 'quick_check_seed': cache,
                  'checkpoint_sha256': file_sha(target/f'models/iter_{latest:04d}.pt'),
                  'training_before': old['training'], 'training_after': config['training'],
                  'elo_pool': base['elo_pool'], 'elo_pairs_preserved': base['elo_pairs_preserved'],
                  'base_migration': 'migration-selfplay-base.json'}
        if report['checkpoint_sha256'] != file_sha(source/f'models/iter_{latest:04d}.pt'):
            raise ValueError('Latest learner/Adam/RNG checkpoint changed')
        atomic_json(target/'migration.json', report)
        (target/'selfplay-ready.json').rename(target/'selfplay-base-ready.json')
        atomic_json(target/'fresh-ready.json', {'status': 'ready', **settings})
        print(json.dumps({'phase': 'fresh_learning_ready', 'source_iteration': latest,
                          'steps': 256, 'fresh_validation_games': 24}), flush=True)
        return report
