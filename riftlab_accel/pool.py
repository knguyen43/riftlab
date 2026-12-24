"""Replay-validated CPU game workers sharing one batched accelerator model."""
from concurrent.futures import ProcessPoolExecutor
import multiprocessing as mp
import time

import riftlab_farm.pool as reference
from .inference import InferenceClient, InferenceService
from .runtime import install

_CLIENT_ARGS = None


def initialize(stop, threads, execution, requests, replies, identities):
    global _CLIENT_ARGS
    reference._initialize(stop, threads)
    install(execution)
    client_id = identities.get(timeout=10)
    _CLIENT_ARGS = requests, replies[client_id], stop, client_id, execution["response_timeout"]
    reference._MeasuredEvaluator = measured_client


def measured_client(model):
    requests, replies, stop, client_id, timeout = _CLIENT_ARGS
    return InferenceClient(requests, replies, stop, client_id, reference.model_hash(model), timeout)


class BatchedPool(reference.SelfPlayPool):
    def __init__(self, workers, threads, execution):
        if workers < 1 or threads < 1:
            raise ValueError("Batched GPU mode requires positive local workers and threads")
        self.workers, self.threads, self.broker = workers, threads, None
        self.context = mp.get_context("spawn")
        self.stop = self.context.Event()
        self.requests = self.context.Queue(maxsize=2 * workers)
        self.replies = [self.context.Queue(maxsize=2) for _ in range(workers)]
        self.identities = self.context.Queue()
        for i in range(workers):
            self.identities.put(i)
        self.service = InferenceService(self.requests, self.replies, self.stop, execution)
        self.executor = ProcessPoolExecutor(workers, mp_context=self.context, initializer=initialize,
            initargs=(self.stop, threads, execution, self.requests, self.replies, self.identities))
        self.stats = {}

    def jobs(self, *args, **kwargs):
        jobs = super().jobs(*args, **kwargs)
        if jobs:
            model, _ = reference.load_checkpoint(jobs[0]["checkpoint"], provenance=jobs[0]["provenance"])
            self.service.set_model(model, jobs[0]["model_sha256"])
        return jobs

    def collect(self, jobs, progress=None):
        yield from super().collect(jobs, progress)
        stats = self.service.stats()
        if stats["error"]:
            raise RuntimeError(stats["error"])
        self.stats["inference"] = stats

    def close(self, cancel=False):
        try:
            super().close(cancel)
        finally:
            self.service.close()
            for channel in [self.requests, *self.replies, self.identities]:
                channel.close()
                channel.join_thread()
