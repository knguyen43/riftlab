"""Versioned learner updates: keep finite SGD; validation is diagnostic only."""
from contextlib import contextmanager, ExitStack
import copy
import hashlib
import json
from pathlib import Path
import secrets
import time

import numpy as np
import torch

from scripts.farm_io import atomic_json
from scripts.fresh_learning import verify_profile as verify_fresh, scheduled_holdouts
from scripts.search_budget import copy_verified

ROOT = Path(__file__).resolve().parents[1]
CONTROLLERS = ('scripts/learner_training.py', 'scripts/train_learner.py')


def controller_hashes():
    return {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in CONTROLLERS}


def verify_profile(config):
    verify_fresh(config)
    settings = config['initialization']['learner_continuation']
    if settings['controller_sources'] != controller_hashes():
        raise ValueError('Learner controller changed; preserve its pinned version')
    if settings['actor'] not in ('champion', 'latest') or settings['update_policy'] != 'all_finite_updates':
        raise ValueError('Unsupported learner recipe')
    return settings


def finite_state(model, optimizer):
    def check(value):
        if isinstance(value, torch.Tensor):
            if not torch.isfinite(value.detach()).all().item():
                raise ValueError('Non-finite learner parameter or optimizer state')
        elif isinstance(value, dict):
            for v in value.values(): check(v)
        elif isinstance(value, (list, tuple)):
            for v in value: check(v)
    check(model.state_dict()); check(optimizer.state_dict())


class SamplingMeter:
    """Observe actual sampler outputs without changing its RNG stream."""
    def __init__(self, rng, groups, iteration):
        self.rng = rng
        self.is_new = np.concatenate([np.full(len(g['rows']), g['iteration'] == iteration, bool) for g in groups])
        self.seen = np.zeros(len(self.is_new), bool)
        self.presentations = self.new_presentations = 0

    def integers(self, low, high, size):
        if low != 0 or high != len(self.seen):
            raise ValueError('Unexpected training sampling range')
        indices = self.rng.integers(low, high, size=size)
        self.presentations += int(indices.size)
        self.new_presentations += int(self.is_new[indices].sum())
        self.seen[indices] = True
        return indices

    def stats(self, attempted, applied, batch):
        new = int(self.is_new.sum()); expected = attempted*min(batch, len(self.seen))
        if self.presentations != expected or attempted != applied:
            raise ValueError('Applied-update/sample accounting differs')
        return {'new_training_positions': new, 'replay_positions': len(self.seen),
                'sample_presentations': self.presentations, 'new_position_presentations': self.new_presentations,
                'unique_replay_positions_sampled': int(self.seen.sum()),
                'unique_new_positions_sampled': int((self.seen & self.is_new).sum()),
                'attempted_presentations_per_new_position': self.presentations/new,
                'applied_presentations_per_new_position': self.presentations/new}


def optimize(model, optimizer, rows, *, steps, batch_size, rng, deadline=None):
    from riftlab_adaptive import runtime
    from riftlab_accel.training import optimize as accelerated
    from riftlab_stable.validation import split_replay, flatten
    from riftlab_canonical.validation import load_bank, update_bank
    from riftlab_selection.training import metrics
    ctx, base, adaptive = runtime.CONTEXT, runtime.BASE, runtime.SETTINGS
    if ctx is None or base is None or adaptive is None or base.value_smoothing != 0:
        raise ValueError('Missing hard-outcome learner context')
    config = json.loads((ctx['run']/'config.json').read_text()); verify_profile(config)
    train, heldout = split_replay(ctx, rows, base.holdout_games)
    fresh = [g for g in heldout if g['iteration'] == ctx['iteration']]
    if len(fresh) != config['initialization']['fresh_learning_continuation']['fresh_validation_games']:
        raise ValueError('Fresh validation games are incomplete')
    history, history_manifest = load_bank(ctx['run'], ctx['provenance'], ctx['source_iteration'])
    if len(history) < adaptive.minimum_validation_games:
        raise ValueError('Historical diagnostic bank is incomplete')
    if {g['seed'] for g in train} & {g['seed'] for g in fresh+history}:
        raise ValueError('Validation/training overlap')
    finite_state(model, optimizer)
    before = metrics(model, fresh, 0.); historical_before = metrics(model, history, 0.)
    atomic_json(ctx['run']/f'validation/before_iter_{ctx["iteration"]:04d}.json', history_manifest)
    update_bank(ctx['run'], heldout, ctx['provenance'], ctx['source_iteration'], ctx['training'], base, adaptive.validation_games)
    started = time.monotonic(); meter = SamplingMeter(rng, train, ctx['iteration'])
    if not meter.is_new.any(): raise ValueError('No new eligible training positions')
    result = accelerated(model, optimizer, flatten(train), steps=steps, batch_size=batch_size, rng=meter, deadline=deadline)
    # There is deliberately no validation-based snapshot selection or restore.
    finite_state(model, optimizer)
    after = metrics(model, fresh, 0.); historical_after = metrics(model, history, 0.)
    done = result['steps']
    result.update(applied_steps=done, accepted_steps=done, accepted_update=done > 0,
                  update_policy='all_finite_updates', training_games=len(train), fresh_validation_games=len(fresh),
                  data_usage=meter.stats(done, done, batch_size), value_smoothing=0.,
                  learning_rate=optimizer.param_groups[0]['lr'], seconds=time.monotonic()-started,
                  validation={'before': before, 'candidate': after, 'retained': after,
                    'historical_before': historical_before, 'historical_after': historical_after,
                    'guard_enabled': False, 'diagnostic_only': True, 'accepted': None,
                    'checked_prefixes': [], 'selection_objective': 'Not used to accept or reject optimizer updates',
                    'split': 'Fresh/historical whole games remain excluded; finite updates are kept'})
    return result


def make_pool(actor, *args, **kwargs):
    """Workers retain the original compatible search/encoding implementation."""
    from riftlab_noise.pool import NoisePool
    from riftlab_accel.pool import BatchedPool
    # Resolve the base jobs method through the MRO rather than the champion
    # override. Native workers only receive an immutable checkpoint and hashes.
    class LearnerPool(NoisePool):
        def jobs(self, folder, model, cfg, module_name, game_config, provenance, iteration, deadline):
            if actor == 'latest':
                self.actor = {'iteration': iteration-1, 'kind': 'latest'}
                jobs = BatchedPool.jobs(self, folder, model, cfg, module_name, game_config, provenance, iteration, deadline)
            else:
                jobs = super().jobs(folder, model, cfg, module_name, game_config, provenance, iteration, deadline)
            self.actor_metadata = {'kind': actor, 'iteration': self.actor['iteration'],
                                   'weights_sha256': jobs[0]['model_sha256']}
            return jobs

        def collect(self, jobs, progress=None):
            for result in super().collect(jobs, progress):
                result['actor'] = dict(self.actor_metadata)
                yield result
            self.stats['actor'] = dict(self.actor_metadata)
    return LearnerPool(*args, **kwargs)


@contextmanager
def adapters(run, config):
    import riftlab_farm.train as farm
    from scripts.evaluation_cache import QuickChecks
    saved = farm.optimize, farm.evaluate
    checks = QuickChecks(run, config, farm.evaluate)
    with scheduled_holdouts(config):
        farm.optimize, farm.evaluate = optimize, checks
        try: yield checks
        finally: farm.optimize, farm.evaluate = saved


def initialize(source, target, *, actor='champion'):
    """Byte-preserving continuation of an already-fresh run; no rule/NN changes."""
    from scripts.train_headless import run_lock
    from scripts.elo_ladder import ladder_lock, file_sha, now
    from scripts.evaluation_mix import _rebase_elo
    from scripts.checkpoint_io import load_checkpoint
    from riftlab_canonical.data import read_shard
    from riftlab_canonical.validation import load_bank
    from riftlab_fastplay.restart import _verify_record
    source, target = Path(source).resolve(), Path(target).resolve()
    if source == target or source.parent != target.parent or target.exists() or actor not in ('champion', 'latest'):
        raise ValueError('A new sibling run and supported actor are required')
    with ExitStack() as locks:
        locks.enter_context(run_lock(source.parent/('.'+source.name+'-launcher')))
        locks.enter_context(run_lock(source)); locks.enter_context(ladder_lock(source))
        old = json.loads((source/'config.json').read_text()); verify_fresh(old)
        summary = json.loads((source/'summary.json').read_text())
        inherited = old['initialization'].get('learner_continuation')
        if inherited: verify_profile(old)
        initialized_clone = inherited and summary['status'] == 'initialized' and summary['latest_iteration'] == inherited['source_iteration']
        if summary['status'] != 'complete' and not initialized_clone:
            raise ValueError('Stop at a committed boundary before continuation')
        latest = summary['latest_iteration']; checkpoint = Path(f'models/iter_{latest:04d}.pt')
        _, payload = load_checkpoint(source/checkpoint, provenance=old['provenance'])
        expected = old['initialization']['optimizer_steps']+sum(m['training']['accepted_steps'] for m in summary['metrics'])
        if not payload.get('rng_state') or {int(s['step']) for s in payload['optimizer']['state'].values()} != {expected}:
            raise ValueError('Missing RNG or inconsistent Adam/history accounting')
        staging = target.with_name(target.name+'.preparing-'+secrets.token_hex(6)); staging.mkdir(); manifest = {}
        for name in ('models', 'data', 'records', 'eval', 'validation', 'controller-sources', 'elo', 'quick-eval-cache'):
            for path in sorted((source/name).rglob('*')):
                if not path.is_file() or path.name in ('.train.lock', 'STOP', 'tracker.json') or path.suffix == '.tmp': continue
                if path.is_symlink(): raise ValueError('Linked continuation artifacts are unsupported')
                relative = path.relative_to(source); manifest[str(relative)] = copy_verified(path, staging/relative)
            print(json.dumps({'phase': 'copy', 'directory': name, 'verified_files': len(manifest)}), flush=True)
        for name in ('metrics.jsonl', 'canonical-bootstrap.json', 'champion.json'):
            manifest[name] = copy_verified(source/name, staging/name)
        config = copy.deepcopy(old); previous_init = copy.deepcopy(old['initialization'])
        settings = {'source_iteration': latest, 'source_run': str(source), 'actor': actor,
                    'update_policy': 'all_finite_updates', 'controller_sources': controller_hashes(),
                    'accepted_steps_semantics': 'Compatibility alias of applied_steps; validation never rejects updates',
                    'parent_checkpoint_sha256': file_sha(source/checkpoint)}
        config['initialization']['learner_continuation'] = settings
        config['initialization']['learner_history_initialization'] = previous_init
        archives = {}
        for value in config['initialization'].values():
            if isinstance(value, dict): archives.update(value.get('controller_sources', {}))
        for name, expected_sha in archives.items():
            destination = staging/'controller-sources'/name
            if destination.exists():
                if file_sha(destination) != expected_sha: raise ValueError('Archived controller differs')
            else:
                if file_sha(ROOT/name) != expected_sha: raise ValueError('Missing compatible controller archive')
                copy_verified(ROOT/name, destination)
        verify_profile(config)
        # A clone of the untouched initialized control has exactly the same
        # immutable data: hash verification replaces repeating identical replays.
        prior = json.loads((source/'migration.json').read_text()) if initialized_clone else None
        reusable = bool(prior and prior.get('status') == 'passed' and prior.get('source_iteration') == latest)
        if reusable:
            old_files = json.loads((source/'migration-files.json').read_text())
            for relative, entry in old_files.items():
                if relative.startswith(('data/', 'data\\', 'records/', 'records\\', 'validation/', 'validation\\')):
                    if manifest[relative]['sha256'] != entry['sha256']: raise ValueError('Previously validated data changed')
            replay = prior['active_replay']
        else:
            replay = []
            for iteration in range(max(1, latest-config['training']['replay_iterations']+1), latest+1):
                rows = read_shard(staging/f'data/iter_{iteration:04d}.npz', config['provenance']); cursor = games = 0
                for line in (staging/f'records/iter_{iteration:04d}.jsonl').read_text().splitlines():
                    record = json.loads(line); count = len(record['trace']) if record['status'] == 'completed' else 0
                    _verify_record(record, rows[cursor:cursor+count], config['provenance']['game_config']); cursor += count
                    games += record['status'] == 'completed'
                if cursor != len(rows): raise ValueError('Replay row boundaries differ')
                replay.append({'iteration': iteration, 'games': games, 'positions': len(rows)})
                print(json.dumps({'phase': 'replay_validation', **replay[-1]}), flush=True)
        bank, bank_manifest = load_bank(staging, config['provenance'], config['initialization']['validation_origin_iteration'])
        with scheduled_holdouts(config):
            from riftlab_canonical.validation import holdout_seeds
            for group, item in zip(bank, bank_manifest['games']):
                if item['kind'] == 'selfplay' and item['seed'] not in holdout_seeds(config['training']['seed'], item['iteration'], config['training']['games'], config['provenance']['stability']['settings']['holdout_games']):
                    raise ValueError('Historical reservation changed')
                if not reusable:
                    _verify_record(json.loads((staging/'validation'/item['record']).read_text()), group['rows'], config['provenance']['game_config'])
        if file_sha(staging/checkpoint) != settings['parent_checkpoint_sha256']: raise ValueError('Checkpoint transfer changed')
        config['initialization'].update(source=str(source), checkpoint=str(source/checkpoint), source_iteration=latest,
            sha256=settings['parent_checkpoint_sha256'], inherited_optimizer_steps=expected,
            replay_positions=sum(x['positions'] for x in replay), replay_iterations=[x['iteration'] for x in replay])
        _rebase_elo(staging/'elo', source, target)
        active = json.loads((staging/'elo/active.json').read_text())['pool']
        state = json.loads((staging/'elo'/active/'state.json').read_text())
        if state['protocol']['simulations'] != 32: raise ValueError('Wrong Elo search budget')
        summary.update(status='initialized', initialization=config['initialization'], finished_at=None)
        atomic_json(staging/'config.json', config); atomic_json(staging/'farm-init.json', config['initialization'])
        atomic_json(staging/'summary.json', summary); atomic_json(staging/'migration-files.json', manifest)
        report = {'status': 'passed', 'created': now(), 'source': str(source), 'target': str(target),
                  'source_iteration': latest, 'settings': settings, 'checkpoint_sha256': settings['parent_checkpoint_sha256'],
                  'verified_files': len(manifest), 'verified_bytes': sum(x['bytes'] for x in manifest.values()),
                  'active_replay': replay, 'replay_validation': 'matching previously verified hashes' if reusable else 'every trajectory replayed',
                  'validation_games_preserved': len(bank), 'elo_pool': active, 'elo_pairs_preserved': len(state['matches']),
                  'pending_elo_batch': state['pending_batch'], 'training_before': old['training'], 'training_after': config['training']}
        atomic_json(staging/'migration.json', report); atomic_json(staging/'learner-ready.json', settings)
        staging.rename(target)
        print(json.dumps({'phase': 'learner_ready', 'target': str(target), 'source_iteration': latest, 'actor': actor}), flush=True)
        return report
