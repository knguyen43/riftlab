"""Version a larger self-play batch without changing historical holdouts or Elo."""
from contextlib import contextmanager, ExitStack
import copy
import hashlib
import json
from pathlib import Path

from scripts.farm_io import atomic_json
from scripts.search_budget import copy_verified, initialize as initialize_search, verify_launcher

ROOT = Path(__file__).resolve().parents[1]
CONTROLLERS = ('scripts/selfplay_budget.py', 'scripts/train_selfplay.py')


def controller_hashes():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in CONTROLLERS}


def games_at(schedule, iteration):
    result = None
    previous = 0
    for entry in schedule:
        start, games = entry['from_iteration'], entry['games']
        if not isinstance(start, int) or start <= previous or not isinstance(games, int) or games < 2:
            raise ValueError('Invalid historical game-budget schedule')
        previous = start
        if iteration >= start:
            result = games
    if not schedule or schedule[0]['from_iteration'] != 1 or result is None:
        raise ValueError('Game-budget schedule must cover every iteration')
    return result


def verify_profile(config):
    verify_launcher(config, 32)
    settings = config['initialization']['selfplay_budget_continuation']
    if settings['controller_sources'] != controller_hashes():
        raise ValueError('Self-play budget controller changed; use its pinned source')
    if games_at(settings['game_budgets'], settings['source_iteration'] + 1) != config['training']['games']:
        raise ValueError('Saved self-play batch differs from its schedule')
    return settings


@contextmanager
def scheduled_holdouts(config):
    """Use each iteration's original game count in both split and bank checks."""
    import riftlab_stable.validation as stable
    import riftlab_adaptive.validation as adaptive
    import riftlab_canonical.validation as canonical
    settings = verify_profile(config)
    original = stable.holdout_seeds

    def reserved(seed, iteration, games, count):
        if seed != config['training']['seed'] or games != config['training']['games']:
            raise ValueError('Holdout request differs from the active training profile')
        return original(seed, iteration, games_at(settings['game_budgets'], iteration), count)

    saved = [(module, module.holdout_seeds) for module in (stable, adaptive, canonical)]
    try:
        for module, _ in saved:
            module.holdout_seeds = reserved
        yield
    finally:
        for module, function in saved:
            module.holdout_seeds = function


def initialize(source, target, *, games=128, elo_pairs=4, workers=16):
    """Copy the learner/Adam/RNG/replay, and retain the identical 32-sim ladder."""
    from scripts.train_headless import run_lock
    from scripts.elo_ladder import ladder_lock, file_sha, now
    from scripts.evaluation_mix import _rebase_elo
    source, target = Path(source).resolve(), Path(target).resolve()
    before = json.loads((source / 'config.json').read_text())
    verify_launcher(before, 32)
    if games < 2 or elo_pairs < 1:
        raise ValueError('Positive self-play and paired Elo budgets required')
    base = initialize_search(source, target, simulations=32, workers=workers)
    with ExitStack() as locks:
        for run in (source.parent / ('.' + source.name + '-launcher'), source, target):
            locks.enter_context(run_lock(run))
        locks.enter_context(ladder_lock(source))
        locks.enter_context(ladder_lock(target))
        latest = base['source_iteration']
        summary = json.loads((source / 'summary.json').read_text())
        if (summary['status'] != 'complete' or summary['latest_iteration'] != latest
                or before != json.loads((source / 'config.json').read_text())):
            raise ValueError('Source changed during the budget continuation')
        config = json.loads((target / 'config.json').read_text())
        init = config['initialization']
        previous = before['initialization'].get('selfplay_budget_continuation')
        schedule = copy.deepcopy(previous['game_budgets']) if previous else [
            {'from_iteration': 1, 'games': before['training']['games']}]
        schedule.append({'from_iteration': latest + 1, 'games': games})
        settings = {'source_iteration': latest, 'game_budgets': schedule,
                    'selfplay_games': games, 'elo_random_pairs': elo_pairs,
                    'elo_champion_pairs': elo_pairs, 'selfplay_workers': workers, 'elo_workers': 2,
                    'controller_sources': controller_hashes(),
                    'validation': 'Historical whole-game reservations use their original batch size.'}
        config['training']['games'] = games
        init['selfplay_budget_continuation'] = settings
        init['evaluation_mix']['elo'].update(random_pairs=elo_pairs, network_pairs=elo_pairs)
        init['exploration'] = 'Root noise, move temperature and search budgets unchanged; more fresh self-play games.'
        init['search_budget_continuation']['replay'] = 'Inherited targets exact; historical holdouts retain their original game budgets.'
        for name in CONTROLLERS:
            copy_verified(ROOT / name, target / 'controller-sources' / name)
        # Keep the new empty ladder as migration evidence, then copy the real
        # same-protocol ladder, including any unfinished plan and recorded pairs.
        empty = target / 'elo-initial-empty'
        empty.mkdir()
        for path in (target / 'elo').iterdir():
            if path.name != '.train.lock':
                path.rename(empty / path.name)
        transferred = {}
        for path in sorted((source / 'elo').rglob('*')):
            relative = path.relative_to(source / 'elo')
            if not path.is_file() or relative.name in ('.train.lock', 'STOP', 'tracker.json'):
                continue
            if path.is_symlink():
                raise ValueError('Refusing linked Elo artifacts')
            transferred[str(relative)] = copy_verified(path, target / 'elo' / relative)
        _rebase_elo(target / 'elo', source, target)
        active = json.loads((target / 'elo/active.json').read_text())
        state = json.loads((target / 'elo' / active['pool'] / 'state.json').read_text())
        source_state = json.loads((source / 'elo' / active['pool'] / 'state.json').read_text())
        if state['protocol'] != source_state['protocol'] or state['matches'] != source_state['matches']:
            raise ValueError('Transferred Elo protocol or results differ')
        if state['protocol']['simulations'] != 32:
            raise ValueError('Cannot mix another search-budget ladder')
        verify_profile(config)
        # Validate every retained reservation with the schedule before allowing
        # training to start. No reclassification of previously trained games.
        with scheduled_holdouts(config):
            from riftlab_canonical.validation import holdout_seeds
            bank = json.loads((target / 'validation/bank.json').read_text())
            for item in bank['games']:
                if item['kind'] == 'selfplay' and item['seed'] not in holdout_seeds(
                        config['training']['seed'], item['iteration'], games,
                        config['provenance']['stability']['settings']['holdout_games']):
                    raise ValueError('Historical validation reservation changed')
        checkpoint = Path('models') / f'iter_{latest:04d}.pt'
        if file_sha(source / checkpoint) != file_sha(target / checkpoint):
            raise ValueError('Learner/Adam/RNG checkpoint changed')
        target_summary = json.loads((target / 'summary.json').read_text())
        target_summary.update(initialization=init, status='initialized')
        atomic_json(target / 'config.json', config)
        atomic_json(target / 'farm-init.json', init)
        atomic_json(target / 'summary.json', target_summary)
        (target / 'migration.json').rename(target / 'migration-search32-base.json')
        report = {'status': 'passed', 'created': now(), 'source': str(source), 'target': str(target),
                  'source_iteration': latest, 'checkpoint_sha256': file_sha(target / checkpoint),
                  'training_before': before['training'], 'training_after': config['training'],
                  'settings': settings, 'elo_pool': active['pool'], 'elo_pairs_preserved': len(state['matches']),
                  'pending_batch': state['pending_batch'], 'elo_files_verified': transferred,
                  'base_migration': 'migration-search32-base.json',
                  'promotion': 'Unchanged 128 head-to-head games, >=55% score, one-sided paired p<=0.01.'}
        atomic_json(target / 'migration.json', report)
        atomic_json(target / 'elo-source-archive.json', {'source_run': str(source), 'ratings_transferred': True,
                    'pool': active['pool'], 'reason': 'Identical evaluation/search protocol; game allocation alone changes.'})
        # The old launcher cannot preserve this run's historical split. Its
        # readiness filename must not allow an accidental unsupported resume.
        (target / 'search32-ready.json').rename(target / 'search32-base-ready.json')
        atomic_json(target / 'selfplay-ready.json', {'status': 'ready', 'source_iteration': latest, **settings})
        print(json.dumps({'phase': 'selfplay_budget_ready', 'target': str(target), 'games': games,
                          'routine_elo_games': 4 * elo_pairs, 'elo_pairs_preserved': len(state['matches'])}), flush=True)
        return report
