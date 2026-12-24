"""One device model, batching inference requests from independent CPU searches."""
import copy
import queue
import threading
import time

import numpy as np
import torch

from riftbound_zero.search import NUM_ACTIONS, NUM_FEATURES, SearchDeadline
from .runtime import select_device


def validate_input(features, legal, players):
    x = np.asarray(features, dtype=np.float32)
    if players != 2 or x.shape != (NUM_FEATURES,) or not np.isfinite(x).all():
        raise ValueError("Inference requires finite Irelia features and exactly two players")
    if len(set(legal)) != len(legal) or any(type(a) not in (int, np.int64, np.int32) or not 0 <= a < NUM_ACTIONS for a in legal):
        raise ValueError("Invalid inference legal-action mask")
    return x


def softmax(x):
    if not len(x):
        return np.empty(0, np.float32)
    e = np.exp(x - np.max(x))
    return e / e.sum()


class BatchNetwork:
    def __init__(self, model, backend="cpu", index=0):
        self.device, self.adapter = select_device(backend, index)
        self.model = copy.deepcopy(model).to(self.device).eval()

    def __call__(self, requests):
        xs = [validate_input(x, legal, players) for x, legal, players in requests]
        if not xs:
            return []
        # DirectML's tensor version-counter path requires no_grad rather than
        # inference_mode. Parameters and the forward itself stay unchanged.
        with torch.no_grad():
            x = torch.from_numpy(np.stack(xs)).to(self.device)
            n = torch.full((len(xs),), 2, dtype=torch.long, device=self.device)
            logits, values, margins = self.model(x, n)
            p, v, m = (a.detach().cpu().numpy() for a in (logits, values, margins))
        if not all(np.isfinite(a).all() for a in (p, v, m)):
            raise ValueError("Accelerator returned a non-finite network prediction")
        return [(softmax(p[i, list(legal)]), softmax(v[i]), m[i].copy()) for i, (_, legal, _) in enumerate(requests)]


class InferenceService:
    def __init__(self, requests, replies, stop, execution):
        self.requests, self.replies, self.stop = requests, replies, stop
        self.execution = execution
        self.closed = threading.Event()
        self.lock = threading.RLock()
        self.network, self.generation, self.error = None, None, None
        self.reset_stats()
        self.thread = threading.Thread(target=self._serve, name="batched-gpu-inference", daemon=True)
        self.thread.start()

    def reset_stats(self):
        self.batches = self.rows = self.max_rows = 0
        self.compute_seconds = 0.0

    def set_model(self, model, generation):
        with self.lock:
            if self.error:
                raise RuntimeError(self.error)
            self.network = BatchNetwork(model, self.execution["backend"], self.execution["device_index"])
            self.generation = generation
            self.reset_stats()

    def _serve(self):
        while not self.closed.is_set():
            try:
                first = self.requests.get(timeout=.05)
            except queue.Empty:
                continue
            batch = [first]
            until = time.monotonic() + self.execution["wait_ms"] / 1000
            while len(batch) < self.execution["max_batch"]:
                try:
                    remaining = until - time.monotonic()
                    batch.append(self.requests.get(timeout=max(0, remaining)))
                except queue.Empty:
                    break
            try:
                with self.lock:
                    if self.error:
                        raise RuntimeError(self.error)
                    if self.network is None or any(req[2] != self.generation for req in batch):
                        raise ValueError("Stale inference generation; refusing mixed checkpoint weights")
                    started = time.monotonic()
                    results = self.network([(r[3], r[4], r[5]) for r in batch])
                    self.compute_seconds += time.monotonic() - started
                    self.batches += 1; self.rows += len(batch); self.max_rows = max(self.max_rows, len(batch))
                for request, result in zip(batch, results):
                    self.replies[request[0]].put((request[1], request[2], result, None), timeout=2)
            except Exception as error:
                self.error = f"{type(error).__name__}: {error}"
                for request in batch:
                    try:
                        self.replies[request[0]].put((request[1], request[2], None, self.error), timeout=.2)
                    except queue.Full:
                        pass
                self.stop.set()

    def stats(self):
        with self.lock:
            return {"backend": self.execution["backend"], "adapter": self.execution["adapter"],
                    "requests": self.rows, "batches": self.batches, "max_batch": self.max_rows,
                    "mean_batch": self.rows / self.batches if self.batches else 0,
                    "compute_seconds": self.compute_seconds, "error": self.error}

    def close(self):
        self.closed.set()
        self.thread.join(10)
        if self.thread.is_alive():
            raise RuntimeError("Inference service did not close cleanly")


class InferenceClient:
    def __init__(self, requests, replies, stop, client_id, generation, timeout):
        self.requests, self.replies, self.stop = requests, replies, stop
        self.client_id, self.generation, self.timeout = client_id, generation, timeout
        self.sequence, self.calls, self.seconds = 0, 0, 0.0

    def __call__(self, features, legal, players=2):
        x = validate_input(features, legal, players)
        if self.stop.is_set():
            raise SearchDeadline("Batched worker stopped by coordinator")
        self.sequence += 1
        started = time.monotonic()
        self.requests.put((self.client_id, self.sequence, self.generation, x.copy(), list(legal), players), timeout=2)
        while True:
            try:
                seq, generation, result, error = self.replies.get(timeout=.1)
                break
            except queue.Empty:
                if self.stop.is_set():
                    raise RuntimeError("GPU inference service stopped")
                if time.monotonic() - started > self.timeout:
                    self.stop.set()
                    raise RuntimeError("GPU inference response timed out; refusing a stalled training job")
        if error:
            raise RuntimeError(error)
        if seq != self.sequence or generation != self.generation:
            raise ValueError("Inference response belongs to another request or checkpoint")
        self.calls += 1; self.seconds += time.monotonic() - started
        return result
