"""Reuse the validated inference service, using the retained champion as actor."""
from concurrent.futures import ProcessPoolExecutor
import multiprocessing as mp

import riftlab_farm.pool as reference
from riftlab_accel.pool import BatchedPool,initialize as accelerator_initialize
from riftlab_accel.inference import InferenceService
from . import runtime
from riftlab_stable.champion import read_champion,checkpoint


def initialize(stop,threads,execution,requests,replies,identities,base,settings):
    accelerator_initialize(stop,threads,execution,requests,replies,identities)
    runtime.configure(base,settings)
    reference.provenance_for=runtime.provenance_for


class AdaptivePool(BatchedPool):
    def __init__(self,workers,threads,execution,base,settings,run):
        if workers<1 or threads<1:raise ValueError("Positive worker/thread counts required")
        self.workers,self.threads,self.broker=workers,threads,None
        self.run,self.settings=run,settings
        self.context=mp.get_context("spawn");self.stop=self.context.Event()
        self.requests=self.context.Queue(maxsize=2*workers)
        self.replies=[self.context.Queue(maxsize=2) for _ in range(workers)]
        self.identities=self.context.Queue()
        for i in range(workers):self.identities.put(i)
        self.service=InferenceService(self.requests,self.replies,self.stop,execution)
        self.executor=ProcessPoolExecutor(workers,mp_context=self.context,initializer=initialize,
            initargs=(self.stop,threads,execution,self.requests,self.replies,self.identities,base,settings))
        self.stats={};self.actor=None
        # Cancelled replies are disposable; persisted records are the recovery boundary.
        for channel in [self.requests,*self.replies,self.identities]:channel.cancel_join_thread()

    def jobs(self,folder,model,cfg,module_name,game_config,provenance,iteration,deadline):
        self.actor=read_champion(self.run)
        if self.actor:
            model,_=reference.load_checkpoint(checkpoint(self.run,self.actor),provenance=provenance)
        return super().jobs(folder,model,cfg,module_name,game_config,provenance,iteration,deadline)

    def collect(self,jobs,progress=None):
        yield from super().collect(jobs,progress)
        self.stats["actor_iteration"]=self.actor["iteration"] if self.actor else None
