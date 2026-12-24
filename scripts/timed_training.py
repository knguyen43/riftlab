"""Observe existing training calls without changing their order or algorithms.

``train_run`` delegates to the currently installed farm coordinator and adapters.
The authoritative report is timing/iter_NNNN.json, written after checkpoint and
summary bookkeeping. Checkpoint metrics contain its stable path, never a guessed
checkpoint duration. Named ``phase_seconds`` are exclusive and additive;
``inclusive_phase_seconds`` expose useful nested totals and must not be summed.
"""
from contextlib import contextmanager, ExitStack
from functools import wraps
from pathlib import Path
import time

from scripts.farm_io import atomic_json

_ACTIVE = False


class PhaseClock:
    """A nested stopwatch whose child time is excluded from its parent."""
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.started = clock()
        self.exclusive = {}
        self.inclusive = {}
        self.calls = {}
        self.stack = []

    @contextmanager
    def measure(self, name):
        frame = [name, self.clock(), 0.]
        self.stack.append(frame)
        try:
            yield
        finally:
            elapsed = self.clock()-frame[1]
            if self.stack.pop() is not frame:
                raise RuntimeError('Phase timing stack changed unexpectedly')
            self.inclusive[name] = self.inclusive.get(name, 0.)+elapsed
            self.exclusive[name] = self.exclusive.get(name, 0.)+max(0., elapsed-frame[2])
            self.calls[name] = self.calls.get(name, 0)+1
            if self.stack:
                self.stack[-1][2] += elapsed

    def snapshot(self, total=None):
        if self.stack:
            raise RuntimeError('Cannot finalize timing during an active phase')
        total = self.clock()-self.started if total is None else total
        phases = dict(self.exclusive)
        accounted = sum(phases.values())
        if accounted > total+1e-6:
            raise RuntimeError('Measured phases exceed iteration wall time')
        phases['other'] = max(0., total-accounted)
        return {'phase_seconds': phases, 'inclusive_phase_seconds': dict(self.inclusive),
                'phase_calls': dict(self.calls), 'iteration_total_seconds': total,
                'accounted_seconds': sum(phases.values())}


class _Observer:
    def __init__(self, run):
        self.run = Path(run).resolve()
        self.iteration = None
        self.timer = None
        self.in_learner = False
        self.optimizer_finished = False
        self.checkpoint_anchor = None
        self.reference_seconds = None
        self.committed = False
        self.completed_reports = []
        self.started = time.monotonic()

    def begin(self, iteration):
        if self.timer is not None:
            self.finish('complete' if self.committed else 'incomplete')
        self.iteration = iteration
        self.timer = PhaseClock()
        self.checkpoint_anchor = self.reference_seconds = None
        self.committed = False

    @contextmanager
    def phase(self, name, *, outer_only=False):
        if self.timer is None or (outer_only and self.timer.stack):
            yield
        else:
            with self.timer.measure(name):
                yield

    def wrapped(self, original, name, *, outer_only=False):
        @wraps(original)
        def call(*args, **kwargs):
            with self.phase(name, outer_only=outer_only):
                return original(*args, **kwargs)
        return call

    def finish(self, status, error=None):
        if self.timer is None:
            return
        ended = time.monotonic()
        # The frozen coordinator records its own iteration start before jobs().
        # Reconstruct that exact total once its pre-checkpoint duration exists.
        measured_wall = ended-self.timer.started
        total = (max(measured_wall, self.reference_seconds+ended-self.checkpoint_anchor)
                 if self.checkpoint_anchor is not None else measured_wall)
        report = {'version': 1, 'status': status, 'iteration': self.iteration,
                  'checkpoint_committed': self.committed,
                  'reference_pre_checkpoint_seconds': self.reference_seconds,
                  **self.timer.snapshot(total),
                  'semantics': {
                      'phase_seconds': 'Exclusive wall times; includes other so their sum equals iteration_total_seconds.',
                      'inclusive_phase_seconds': 'Nested spans; do not add these to exclusive phase times.',
                      'selfplay': 'Complete collect/yield span including trace validation, ordered sample loading and record writing.',
                      'optimizer': 'Accelerated optimizer call only; validation/bank/finite-state work is measured separately.',
                      'pool_counters': 'Existing inference and replay-validation counters overlap selfplay and are not additional phases.',
                      'total': 'Coordinator iteration start through final train_run bookkeeping; startup before the iteration is excluded.'}}
        if error is not None:
            report['error'] = f'{type(error).__name__}: {error}'
        atomic_json(self.run/f'timing/iter_{self.iteration:04d}.json', report)
        atomic_json(self.run/'latest-timing.json', report)
        self.completed_reports.append(report)
        self.timer = None


class _TimedPool:
    def __init__(self, pool, observer):
        self._pool, self._observer = pool, observer

    def __getattr__(self, name):
        return getattr(self._pool, name)

    def jobs(self, folder, model, cfg, module_name, game_config, provenance, iteration, deadline):
        self._observer.begin(iteration)
        with self._observer.phase('selfplay_preparation'):
            return self._pool.jobs(folder, model, cfg, module_name, game_config, provenance, iteration, deadline)

    def collect(self, jobs, progress=None):
        with self._observer.phase('selfplay'):
            yield from self._pool.collect(jobs, progress)


@contextmanager
def _instrument(observer):
    global _ACTIVE
    if _ACTIVE:
        raise RuntimeError('Nested instrumented training is unsupported')
    import riftlab_farm.train as farm
    import riftlab_accel.training as acceleration
    import riftlab_stable.validation as stable
    import riftlab_canonical.validation as canonical
    import riftlab_selection.training as selection
    import scripts.learner_training as learner
    _ACTIVE = True
    try:
        with ExitStack() as stack:
            def replace(module, name, function):
                previous = getattr(module, name)
                setattr(module, name, function)
                stack.callback(setattr, module, name, previous)

            for name, phase in [('write_shard','shard_write'), ('read_shard','replay_read')]:
                replace(farm, name, observer.wrapped(getattr(farm, name), phase))
            for name in ['_atomic_json', '_append_json', 'prune_committed_cache']:
                replace(farm, name, observer.wrapped(getattr(farm, name), 'bookkeeping', outer_only=True))

            original_optimize = farm.optimize
            @wraps(original_optimize)
            def optimize(*args, **kwargs):
                observer.in_learner, observer.optimizer_finished = True, False
                try:
                    with observer.phase('learner_overhead'):
                        return original_optimize(*args, **kwargs)
                finally:
                    observer.in_learner = False
            replace(farm, 'optimize', optimize)

            original_accelerated = acceleration.optimize
            @wraps(original_accelerated)
            def accelerated(*args, **kwargs):
                with observer.phase('optimizer'):
                    result = original_accelerated(*args, **kwargs)
                observer.optimizer_finished = True
                return result
            replace(acceleration, 'optimize', accelerated)

            original_metrics = selection.metrics
            @wraps(original_metrics)
            def metrics(*args, **kwargs):
                phase = 'validation_after' if observer.optimizer_finished else 'validation_before'
                with observer.phase(phase):
                    return original_metrics(*args, **kwargs)
            replace(selection, 'metrics', metrics)
            for module, name, phase in [(stable,'split_replay','validation_split'),
                    (canonical,'load_bank','validation_bank_read'), (canonical,'update_bank','validation_bank_update'),
                    (learner,'finite_state','finite_checks'), (learner,'atomic_json','validation_manifest_write')]:
                replace(module, name, observer.wrapped(getattr(module, name), phase))

            original_evaluate = farm.evaluate
            @wraps(original_evaluate)
            def evaluate(*args, **kwargs):
                phase = 'quick_previous' if kwargs.get('opponent') is not None else 'quick_random'
                with observer.phase(phase):
                    return original_evaluate(*args, **kwargs)
            replace(farm, 'evaluate', evaluate)

            original_save = farm.save_checkpoint
            @wraps(original_save)
            def save(*args, **kwargs):
                metric = kwargs.get('extra', {}).get('metrics')
                if observer.timer is not None and metric is not None:
                    observer.reference_seconds = metric['seconds']
                    observer.checkpoint_anchor = time.monotonic()
                    metric['phase_timing'] = {'version':1,
                        'report':f'timing/iter_{observer.iteration:04d}.json',
                        'scope':'Complete phase report is written after checkpoint and final bookkeeping.'}
                with observer.phase('checkpoint_commit'):
                    result = original_save(*args, **kwargs)
                observer.committed = True
                return result
            replace(farm, 'save_checkpoint', save)
            yield
    finally:
        _ACTIVE = False


def train_run(run, cfg, *, workers=2, pool=None, **kwargs):
    """Run the installed trainer with complete, additive per-iteration timings."""
    import riftlab_farm.train as farm
    if pool is None:
        with farm.SelfPlayPool(workers=workers, threads=cfg.torch_threads) as owned:
            return train_run(run, cfg, workers=workers, pool=owned, **kwargs)
    observer = _Observer(run)
    failure = None
    try:
        with _instrument(observer):
            result = farm.train_run(run, cfg, workers=workers, pool=_TimedPool(pool, observer), **kwargs)
        return result
    except BaseException as error:
        failure = error
        raise
    finally:
        status = 'complete' if failure is None and observer.committed else (
            'interrupted' if isinstance(failure, KeyboardInterrupt) else 'failed' if failure else 'incomplete')
        try:
            observer.finish(status, failure)
        except Exception:
            # A reporting failure must not replace the engine/storage failure
            # that prevented a checkpoint. Successful calls still fail loudly.
            if failure is None:
                raise
