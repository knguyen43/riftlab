"""Protocol-5 in-memory cloning scoped to spawned self-play actors."""
import multiprocessing as mp
import pickle
from concurrent.futures import ProcessPoolExecutor

from scripts.local_cpu_pool import CpuNoisePool, initialize


def memory_clone(game):
    return pickle.loads(pickle.dumps(game, protocol=5))


def initialize_clone(*args):
    from riftlab_canonical.game import Game
    initialize(*args)
    Game.clone = memory_clone


class ClonePool(CpuNoisePool):
    def __init__(self, workers, threads, execution, base, settings, run, *, noise_fraction=.1, actor='champion'):
        from riftlab_noise.runtime import validate_fraction
        validate_fraction(noise_fraction)
        if min(workers, threads) < 1 or actor not in ('champion', 'latest'):
            raise ValueError('Invalid actor pool settings')
        self.workers, self.threads, self.broker, self.run = workers, threads, None, run
        self.context = mp.get_context('spawn')
        self.stop = self.context.Event()
        self.executor = ProcessPoolExecutor(workers, mp_context=self.context, initializer=initialize_clone,
            initargs=(self.stop, threads, execution, base, settings, noise_fraction))
        self.actor_kind, self.actor, self.actor_metadata = actor, None, None
        self.stats = {}

    def collect(self, jobs, progress=None):
        yield from super().collect(jobs, progress)
        self.stats['execution']['game_clone'] = 'pickle5-in-memory'
