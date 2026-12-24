"""Local actor inference, preserving the saved rules/search compatibility ID.

``execution`` is the immutable compatibility provenance of the source run. The
actual actor inference route is explicitly recorded as ``local_cpu`` in pool
statistics; it never creates a DirectML service or rewrites that provenance.
The optimizer can continue to use the source execution backend independently.
"""
from concurrent.futures import ProcessPoolExecutor
import multiprocessing as mp

import riftlab_farm.pool as reference
from riftlab_noise.runtime import activated, validate_fraction
from riftlab_stable.champion import read_champion, checkpoint

_WORKER_CONTEXT = None


def initialize(stop, threads, execution, base, settings, noise_fraction):
    global _WORKER_CONTEXT
    reference._initialize(stop, threads)
    # Activation changes the episode, encoding and checkpoint dispatch. It
    # configures compatibility metadata but creates no accelerator allocation.
    _WORKER_CONTEXT = activated(execution, base, settings, noise_fraction=noise_fraction)
    _WORKER_CONTEXT.__enter__()


class CpuNoisePool(reference.SelfPlayPool):
    def __init__(self, workers, threads, execution, base, settings, run, *,
                 noise_fraction=.1, actor='champion'):
        if type(workers) is not int or workers < 1 or type(threads) is not int or threads < 1:
            raise ValueError('Positive local worker and thread counts required')
        if actor not in ('champion', 'latest'):
            raise ValueError('Unsupported actor')
        validate_fraction(noise_fraction)
        self.workers, self.threads, self.broker, self.run = workers, threads, None, run
        self.context = mp.get_context('spawn')
        self.stop = self.context.Event()
        self.executor = ProcessPoolExecutor(workers, mp_context=self.context, initializer=initialize,
            initargs=(self.stop, threads, execution, base, settings, noise_fraction))
        self.actor_kind, self.actor, self.actor_metadata = actor, None, None
        self.stats = {}

    def jobs(self, folder, model, cfg, module_name, game_config, provenance, iteration, deadline):
        self.actor = read_champion(self.run) if self.actor_kind == 'champion' else None
        if self.actor:
            model, _ = reference.load_checkpoint(checkpoint(self.run, self.actor), provenance=provenance)
        jobs = super().jobs(folder, model, cfg, module_name, game_config, provenance, iteration, deadline)
        if jobs:
            self.actor_metadata = {'kind': self.actor_kind,
                'iteration': self.actor['iteration'] if self.actor else iteration-1,
                'weights_sha256': jobs[0]['model_sha256']}
        return jobs

    def collect(self, jobs, progress=None):
        totals = {}
        for result in super().collect(jobs, progress):
            for key, value in result.get('fastplay', {}).items():
                totals[key] = totals.get(key, 0)+value
            result['actor'] = dict(self.actor_metadata)
            result['actual_inference_route'] = 'local_cpu'
            yield result
        self.stats.update(fastplay=totals, actor=dict(self.actor_metadata),
            actor_iteration=self.actor_metadata['iteration'],
            execution={'inference_route': 'local_cpu', 'backend': 'cpu',
                       'model_placement': 'one CPU model per spawned actor',
                       'threads_per_worker': self.threads,
                       'compatibility_provenance_unchanged': True})
