"""The existing shared-device worker pool with the exploration adapter installed."""
from concurrent.futures import ProcessPoolExecutor
import multiprocessing as mp

from riftlab_accel.pool import initialize as accelerator_initialize
from riftlab_accel.inference import InferenceService
from riftlab_fastplay.pool import FastPlayPool
from .runtime import activated,validate_fraction

_WORKER_CONTEXT=None


def initialize(stop,threads,execution,requests,replies,identities,base,settings,noise_fraction):
    global _WORKER_CONTEXT
    accelerator_initialize(stop,threads,execution,requests,replies,identities)
    _WORKER_CONTEXT=activated(execution,base,settings,noise_fraction=noise_fraction)
    _WORKER_CONTEXT.__enter__()


class NoisePool(FastPlayPool):
    def __init__(self,workers,threads,execution,base,settings,run,*,noise_fraction=.1):
        if workers<1 or threads<1:raise ValueError('Positive worker counts required')
        validate_fraction(noise_fraction)
        self.workers,self.threads,self.broker,self.run=workers,threads,None,run
        self.context=mp.get_context('spawn');self.stop=self.context.Event()
        self.requests=self.context.Queue(maxsize=2*workers)
        self.replies=[self.context.Queue(maxsize=2) for _ in range(workers)]
        self.identities=self.context.Queue()
        for i in range(workers):self.identities.put(i)
        self.service=InferenceService(self.requests,self.replies,self.stop,execution)
        self.executor=ProcessPoolExecutor(workers,mp_context=self.context,initializer=initialize,
            initargs=(self.stop,threads,execution,self.requests,self.replies,self.identities,base,settings,noise_fraction))
        self.stats={};self.actor=None
        for channel in [self.requests,*self.replies,self.identities]:channel.cancel_join_thread()
