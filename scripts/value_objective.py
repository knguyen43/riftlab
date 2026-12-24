"""Continue a stopped run with exact outcome training and aligned selection.

Zero smoothing is already supported by the frozen trainer. This migration
changes only that setting, preserving model/Adam/RNG tensors, replay arrays,
reservations and completed evaluation evidence. Old files remain in the source.
"""
import copy
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import secrets
import shutil

from scripts.farm_io import atomic_json


def hard_provenance(config):
    from riftlab_stable.runtime import Settings as BaseSettings
    from riftlab_adaptive.runtime import Settings
    from riftlab_fastplay.runtime import provenance_for
    old = config['provenance']
    if 'fastplay' not in old or old['stability']['settings']['value_smoothing'] == 0:
        raise ValueError('Expected a fast-play source with nonzero value smoothing')
    base = replace(BaseSettings(**old['stability']['settings']), value_smoothing=0.)
    settings = Settings(**old['adaptive']['settings'])
    new = provenance_for(None, old['game_config'], old['acceleration']['execution'], base, settings)
    expected = copy.deepcopy(old)
    expected['stability']['settings']['value_smoothing'] = 0.
    if new != expected:
        raise ValueError('Value continuation may change only value_smoothing')
    return new, base, settings


def reseal_shard(path, old, new):
    """Replace provenance only; all feature, policy and outcome arrays stay exact."""
    import io
    import zipfile
    import numpy as np
    from riftbound_zero.train import _canonical
    metadata=io.BytesIO()
    np.save(metadata,np.asarray(_canonical(new)),allow_pickle=False)
    with zipfile.ZipFile(path,'a') as archive:
        names=archive.namelist()
        if len(names)!=len(set(names)):raise ValueError('Duplicate NPZ members')
        original=np.load(io.BytesIO(archive.read('provenance.npy')),allow_pickle=False)
        if json.loads(str(original.item()))!=old:
            raise ValueError(f'Unexpected replay provenance: {path}')
        # Retain the original compressed array members. Replace the small
        # provenance member in the central directory, with no duplicate name.
        # Its obsolete bytes stay unreachable; NumPy sees one current entry.
        archive.filelist.remove(archive.getinfo('provenance.npy'))
        del archive.NameToInfo['provenance.npy']
        archive.writestr('provenance.npy',metadata.getvalue(),compress_type=zipfile.ZIP_DEFLATED)


def carry_elo(source, staging, old, new, checkpoint_hashes, *,
              basis='Identical weights, inference and search; only future training/selection label smoothing changed.'):
    """Carry evidence only across this explicitly training-only setting change."""
    from scripts.elo_ladder import Ladder, file_sha
    from scripts.evaluate_strength import input_model
    root = staging / 'elo'
    if not (root / 'active.json').exists():
        return {'recorded_pairs': 0}
    active = json.loads((root / 'active.json').read_text(encoding='utf-8'))
    old_folder = root / active['pool']
    state = json.loads((old_folder / 'state.json').read_text(encoding='utf-8'))
    if state['pending_batch']:
        raise ValueError('Finish the source Elo batch before migration')
    if state['protocol']['provenance'] != {k: v for k, v in old.items() if k != 'farm'}:
        raise ValueError('Source Elo provenance differs')
    latest = max(int(p.stem.split('_')[1]) for p in (staging / 'models').glob('iter_*.pt'))
    ladder = Ladder(staging, input_model(staging / f'models/iter_{latest:04d}.pt'), state['protocol']['simulations'])
    expected_protocol = copy.deepcopy(state['protocol'])
    expected_protocol['provenance'] = {k: v for k, v in new.items() if k != 'farm'}
    if ladder.protocol != expected_protocol:
        raise ValueError('Inference/search protocol changed')
    infos = {}
    for name, info in state['models'].items():
        if checkpoint_hashes[name + '.pt'] != info['sha256']:
            raise ValueError('Rated source checkpoint changed')
        infos[name] = input_model(staging / f'models/{name}.pt')
    migrated = copy.deepcopy(state)
    migrated.update(protocol=ladder.protocol, models=infos)
    for item in migrated['best_history']:
        if item['name'] in infos:
            item['source_checkpoint_sha256'] = item['sha256']
            item['sha256'] = infos[item['name']]['sha256']
    for directory in ('matches', 'batches'):
        if (old_folder / directory).exists():
            shutil.copytree(old_folder / directory, ladder.folder / directory)
    for plan_path in (ladder.folder / 'batches').glob('*/plan*.json'):
        plan = json.loads(plan_path.read_text(encoding='utf-8'))
        plan['protocol'] = ladder.protocol
        for job in plan['jobs']:
            job['candidate'] = infos[f"iter_{job['candidate']['iteration']:04d}"]
            if job['opponent']:
                job['opponent'] = infos[f"iter_{job['opponent']['iteration']:04d}"]
        plan['training_only_migration_from_pool'] = active['pool']
        atomic_json(plan_path, plan)
    ladder.state = migrated
    ladder.publish()
    if ladder.state['matches'] != state['matches']:
        raise ValueError('Recorded Elo evidence changed')
    for path in (old_folder / 'matches').glob('*.json'):
        if file_sha(path) != file_sha(ladder.folder / 'matches' / path.name):
            raise ValueError('Recorded Elo match file changed')
    return {'source_pool': active['pool'], 'target_pool': ladder.pool,
        'recorded_pairs': len(state['matches']), 'last_evaluated_iteration': state['last_evaluated_iteration'],
        'basis': basis,
        'original_pool_archived': True}


def initialize(source, target, *, change=None):
    from scripts.train_headless import run_lock
    from scripts.elo_ladder import ladder_lock
    source, target = Path(source).resolve(), Path(target).resolve()
    if source == target or target.exists() or source.parent != target.parent:
        raise ValueError('Value continuation requires a new sibling run')
    if not (source / 'config.json').exists():
        raise ValueError('Missing source run')
    # Source writers must have exited, not merely published a complete summary.
    with run_lock(source), ladder_lock(source):
        return _initialize(source, target, change=change)


def _initialize(source, target, *, change=None):
    import numpy as np
    import torch
    from scripts.checkpoint_io import load_checkpoint
    from scripts.evaluate_strength import input_model
    from scripts.elo_ladder import file_sha
    from scripts.evaluation_mix import _rebase_elo
    from riftlab_canonical.data import read_shard
    from riftlab_canonical.validation import load_bank
    from riftlab_fastplay.restart import _verify_record
    from riftlab_stable.champion import read_champion, checkpoint, publish

    config = json.loads((source / 'config.json').read_text(encoding='utf-8'))
    summary = json.loads((source / 'summary.json').read_text(encoding='utf-8'))
    if summary['status'] != 'complete':
        raise ValueError('Source trainer must finish its current iteration')
    new, base, settings = (change['provenance_builder'] if change else hard_provenance)(config)
    old = config['provenance']
    latest = summary['latest_iteration']
    latest_path = source / f'models/iter_{latest:04d}.pt'
    info = input_model(latest_path)
    _, payload = load_checkpoint(latest_path, provenance=old)
    if not payload.get('optimizer') or not payload.get('rng_state'):
        raise ValueError('Source lacks Adam/RNG state')
    counters = {int(v['step']) for v in payload['optimizer']['state'].values()}
    offset = config['initialization']['optimizer_steps']
    if len(counters) != 1 or next(iter(counters)) != offset + sum(m['training']['accepted_steps'] for m in summary['metrics']):
        raise ValueError('Source optimizer/history accounting differs')
    champion = read_champion(source)
    if not champion:
        raise ValueError('Missing source playing champion')
    checkpoint(source, champion)
    elo_active = source / 'elo/active.json'
    if elo_active.exists():
        pool = json.loads(elo_active.read_text(encoding='utf-8'))['pool']
        if json.loads((source / 'elo' / pool / 'state.json').read_text(encoding='utf-8'))['pending_batch']:
            raise ValueError('Finish the source Elo batch before migration')

    staging = target.with_name(target.name + '.preparing-' + secrets.token_hex(6))
    staging.mkdir()
    hashes = {}
    (staging / 'models').mkdir()
    for path in sorted((source / 'models').glob('iter_*.pt')):
        hashes[path.name] = file_sha(path)
        item = torch.load(path, map_location='cpu', weights_only=True)
        if item['provenance'] != old:
            raise ValueError('Source numbered checkpoint provenance differs')
        item['provenance'] = new
        transfer = {
            'source_checkpoint_sha256': hashes[path.name], 'change_after_iteration': latest,
            'weights_adam_rng_preserved': True}
        if change:
            transfer.update(change['transfer_extra'])
        else:
            transfer['source_value_smoothing'] = old['stability']['settings']['value_smoothing']
        item.setdefault('extra', {})[change['transfer_key'] if change else 'value_objective_transfer'] = transfer
        torch.save(item, staging / 'models' / path.name)
    for directory in ('data', 'records', 'eval', 'validation', 'elo'):
        if (source / directory).exists():
            shutil.copytree(source / directory, staging / directory,
                ignore=shutil.ignore_patterns('.train.lock', 'STOP', 'tracker.json'))
    for name in ('metrics.jsonl', 'canonical-bootstrap.json'):
        shutil.copy2(source / name, staging / name)
    for directory in ('data', 'validation'):
        for path in sorted((staging / directory).glob('*.npz')):
            reseal_shard(path, old, new)
    bank_path = staging / 'validation/bank.json'
    bank = json.loads(bank_path.read_text(encoding='utf-8'))
    bank['provenance'] = new
    for item in bank['games']:
        item['sha256'] = file_sha(staging / 'validation' / item['file'])
    atomic_json(bank_path, bank)

    # Check active replay against actual engine traces before publishing the fork.
    replay = []
    for iteration in range(max(1, latest-config['training']['replay_iterations']+1), latest+1):
        rows = read_shard(staging / f'data/iter_{iteration:04d}.npz', new)
        cursor = games = 0
        for line in (staging / f'records/iter_{iteration:04d}.jsonl').read_text(encoding='utf-8').splitlines():
            record = json.loads(line)
            count = len(record['trace']) if record['status'] == 'completed' else 0
            _verify_record(record, rows[cursor:cursor+count], new['game_config'])
            cursor += count
            games += record['status'] == 'completed'
        if cursor != len(rows):
            raise ValueError('Unassigned active replay rows')
        replay.append({'iteration': iteration, 'games': games, 'positions': len(rows)})
    origin = config['initialization']['validation_origin_iteration']
    groups, manifest = load_bank(staging, new, origin)
    if len(groups) < settings.minimum_validation_games:
        raise ValueError('Insufficient reserved validation games')
    for group, item in zip(groups, manifest['games']):
        record = json.loads((staging / 'validation' / item['record']).read_text(encoding='utf-8'))
        _verify_record(record, group['rows'], new['game_config'])

    old_init = config['initialization']
    init = {**copy.deepcopy(old_init), 'mode': 'hard_value_continuation', 'source': str(source),
        'checkpoint': str(latest_path), 'sha256': info['sha256'], 'source_iteration': latest,
        'reference_iteration': champion['iteration'], 'inherited_optimizer_steps': next(iter(counters)),
        'history_initialization': old_init, 'objective_change_after_iteration': latest,
        'objective': 'Exact terminal-outcome value CE plus policy CE in training and equal-game prefix selection',
        'value_smoothing_before': old['stability']['settings']['value_smoothing'], 'value_smoothing_after': 0.,
        'exploration': 'Unchanged search code, root Dirichlet alpha .3/fraction .25, temperature schedule and search budgets',
        'optimizer': 'All model weights, Adam counters/moments and RNG states preserved exactly; metadata resealed',
        'replay_positions': sum(r['positions'] for r in replay), 'replay_iterations': [r['iteration'] for r in replay],
        'value_objective_source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    if change:
        init.update(change['initialization_extra'])
        init['objective_change_after_iteration'] = old_init.get('objective_change_after_iteration', latest)
        for key in ('value_objective_source_sha256','value_smoothing_before','value_smoothing_after'):
            if key in old_init:init[key]=old_init[key]
        init['noise_change_after_iteration'] = latest
        init['continuation_source_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    config.update(provenance=new, initialization=init)
    summary.update(provenance=new, initialization=init, status='initialized', finished_at=None)
    atomic_json(staging / 'farm-init.json', init)
    atomic_json(staging / 'config.json', config)
    atomic_json(staging / 'summary.json', summary)
    elo = carry_elo(source, staging, old, new, hashes,
        **({'basis': change['elo_basis']} if change else {}))
    publish(staging, champion['iteration'], {'kind': 'retained champion; self-play root noise changed' if change else 'retained champion; future value objective changed',
        'source_run': str(source), 'source_checkpoint_sha256': champion['sha256'],
        'note': ('Identical actor weights, inference, evaluation search and promotion rules; only self-play root noise changes.'
                 if change else 'Identical actor weights, inference, search and exploration. Promotion rules unchanged.')})
    _rebase_elo(staging / 'elo', staging, target)
    report = {'status': 'passed', 'at': datetime.now(timezone.utc).isoformat(),
        'source': str(source), 'target': str(target), 'source_iteration': latest,
        'source_provenance': old, 'target_provenance': new, 'initialization': init,
        'source_checkpoint_hashes': hashes, 'active_replay_verified': replay,
        'reserved_validation_games_verified': len(groups), 'elo': elo,
        'historical_metrics': 'Copied unchanged; pre-fork metrics retain their original value_smoothing and selection scores',
        'exploration_unchanged': not bool(change)}
    if change:
        report['only_algorithm_change'] = change['description']
    atomic_json(staging / 'migration.json', report)
    atomic_json(staging / (change['ready_name'] if change else 'value-ready.json'),
        {'status': 'ready', 'value_smoothing': new['stability']['settings']['value_smoothing'], 'change_after_iteration': latest,
         **({'root_noise_fraction': new['selfplay_noise']['fraction']} if change else {})})
    if target.exists() or staging.parent != target.parent or source.parent != target.parent:
        raise ValueError('Publication path changed')
    staging.rename(target)
    return report
