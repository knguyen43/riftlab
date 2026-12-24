"""Version execution scheduling independently of the unchanged learning recipe."""
from contextlib import ExitStack
import copy
import hashlib
import json
from pathlib import Path

from scripts.farm_io import atomic_json
from scripts.learner_budget import verify_profile as verify_budget

ROOT = Path(__file__).resolve().parents[1]
CONTROLLERS = ('scripts/efficient_runtime.py', 'scripts/train_efficient.py',
               'scripts/parallel_quick.py', 'scripts/timed_training.py', 'scripts/local_cpu_pool.py')


def controller_hashes():
    return {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in CONTROLLERS}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def verify_profile(config):
    verify_budget(config)
    profile = config['initialization']['efficient_runtime']
    if profile['controller_sources'] != controller_hashes():
        raise ValueError('Efficient runtime sources changed; preserve the pinned version')
    if profile['selfplay_inference'] not in ('local_cpu', 'shared_directml'):
        raise ValueError('Unsupported self-play inference runtime')
    if type(profile['quick_workers']) is not int or profile['quick_workers'] < 1:
        raise ValueError('Invalid parallel diagnostic worker count')
    if profile['training_identity'] != config['training'] or profile['inference_provenance_sha256'] != digest(config['provenance']):
        raise ValueError('Training recipe or inference compatibility changed')
    return profile


def make_pool(profile, actor, workers, threads, execution, base, settings, run, *, noise_fraction=.1):
    if profile['selfplay_inference'] == 'local_cpu':
        from scripts.local_cpu_pool import CpuNoisePool
        return CpuNoisePool(workers, threads, execution, base, settings, run,
                            noise_fraction=noise_fraction, actor=actor)
    from scripts.learner_training import make_pool as shared_pool
    return shared_pool(actor, workers, threads, execution, base, settings, run,
                       noise_fraction=noise_fraction)


def configure(run, *, selfplay_inference, quick_workers=4, benchmark=None):
    """Update only runtime metadata while the trainer and Elo are stopped."""
    from scripts.train_headless import run_lock
    from scripts.elo_ladder import ladder_lock, file_sha, now
    from scripts.search_budget import copy_verified
    run = Path(run).resolve()
    if selfplay_inference not in ('local_cpu', 'shared_directml') or quick_workers < 1:
        raise ValueError('Invalid runtime selection')
    with ExitStack() as locks:
        locks.enter_context(run_lock(run.parent/('.'+run.name+'-launcher')))
        locks.enter_context(run_lock(run))
        locks.enter_context(ladder_lock(run))
        config = json.loads((run/'config.json').read_text())
        verify_budget(config)
        if 'efficient_runtime' in config['initialization']:
            profile = verify_profile(config)
            if (profile['selfplay_inference'], profile['quick_workers']) != (selfplay_inference, quick_workers):
                raise ValueError('A different runtime is already configured')
            if not (run/'efficient-ready.json').exists() or (run/'learner-budget-ready.json').exists():
                raise ValueError('Incomplete runtime transition')
            return profile
        summary = json.loads((run/'summary.json').read_text())
        if summary['status'] != 'complete':
            raise ValueError('A complete committed checkpoint is required')
        latest = summary['latest_iteration']
        checkpoint = run/f'models/iter_{latest:04d}.pt'
        checkpoint_sha = file_sha(checkpoint)
        archive = run/'runtime-upgrade'/f'iter_{latest:04d}'
        archive.mkdir(parents=True, exist_ok=True)
        before = {name: json.loads((run/name).read_text()) for name in
                  ('config.json', 'farm-init.json', 'summary.json', 'learner-budget-ready.json')}
        for name, value in before.items():
            atomic_json(archive/name, value)
        profile = {'version': 1, 'source_iteration': latest, 'parent_checkpoint_sha256': checkpoint_sha,
                   'selfplay_inference': selfplay_inference, 'quick_workers': quick_workers,
                   'quick_evaluation': 'Same seeds, both seats, immutable models, paired scoring; parallel CPU games.',
                   'optimizer_backend': config['provenance']['acceleration']['execution']['backend'],
                   'training_identity': copy.deepcopy(config['training']),
                   'inference_provenance_sha256': digest(config['provenance']),
                   'controller_sources': controller_hashes(),
                   'compatibility': 'Original rules/search/features/weights protocol is unchanged. Actual execution is recorded separately.'}
        if benchmark is not None:
            benchmark = Path(benchmark).resolve()
            report = json.loads(benchmark.read_text())
            if report.get('status') not in ('passed', 'complete'):
                raise ValueError('Runtime benchmark is incomplete')
            plan = report.get('plan', {})
            if (plan.get('format') != 'riftlab-runtime-benchmark-v1' or
                    plan.get('config_sha256') != file_sha(run/'config.json') or
                    plan.get('source_latest_iteration') != latest):
                raise ValueError('Runtime benchmark does not match this checkpoint boundary and configuration')
            recommended = report.get('recommended_route')
            actual = 'directml' if selfplay_inference == 'shared_directml' else 'local_cpu'
            if recommended is not None and actual != recommended:
                raise ValueError('Chosen route differs from the matched benchmark winner')
            profile['benchmark'] = {'path': str(benchmark), 'sha256': file_sha(benchmark)}
        config['initialization']['efficient_runtime'] = profile
        verify_profile(config)
        for name, expected in controller_hashes().items():
            destination = run/'controller-sources'/name
            if destination.exists():
                if file_sha(destination) != expected:
                    raise ValueError('Archived execution controller differs')
            else:
                copy_verified(ROOT/name, destination)
        summary['initialization'] = config['initialization']
        ready = {'status': 'ready', 'at': now(), **profile,
                 'preserved': 'Checkpoint bytes including Adam/RNG; complete training identity, inference provenance, replay, reservations, champion and Elo pool.'}
        try:
            atomic_json(run/'config.json', config)
            atomic_json(run/'farm-init.json', config['initialization'])
            atomic_json(run/'summary.json', summary)
            atomic_json(run/'efficient-ready.json', ready)
            (run/'learner-budget-ready.json').unlink()
            if file_sha(checkpoint) != checkpoint_sha:
                raise ValueError('Checkpoint changed during execution transition')
            atomic_json(archive/'report.json', ready)
        except BaseException:
            for name, value in before.items():
                atomic_json(run/name, value)
            (run/'efficient-ready.json').unlink(missing_ok=True)
            raise
        return profile
