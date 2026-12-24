"""Merge local futures and remote leases into one canonically ordered batch."""
import json
from pathlib import Path
import time

from riftbound_zero.train import read_shard
from .pool import _play, file_hash, validate_result


def collect(pool, jobs, progress):
    broker = pool.broker
    started, validation = time.monotonic(), 0.0
    ready, todo, pending, routes = {}, [], {}, []
    cached = 0
    for job in jobs:
        manifest = Path(job["folder"])/"result.json"
        if manifest.exists():
            tick = time.monotonic()
            result, _ = validate_result(job)
            validation += time.monotonic()-tick
            if result["status"] == "completed":
                ready[job["game_index"]] = job
                cached += 1
                if progress:
                    progress(job,result,True)
                continue
            manifest.unlink()
        todo.append(job)
    broker.begin(todo)
    try:
        while len(ready) < len(jobs):
            expired = any(j["deadline"] is not None and time.monotonic() >= j["deadline"] for j in todo)
            if expired:
                pool.stop.set()
                broker.end()
                for future in pending:
                    future.cancel()
                for future in pending:
                    if not future.cancelled():
                        future.result()
                break
            while len(pending) < pool.workers:
                job = broker.claim("coordinator-local", local=True)
                if job is None:
                    break
                pending[pool.executor.submit(_play,job)] = job
            for future in list(pending):
                if future.done():
                    job = pending.pop(future)
                    future.result()
                    broker.done_local(job)
            for job, route, worker in broker.take_completed():
                tick = time.monotonic()
                result, _ = validate_result(job)
                validation += time.monotonic()-tick
                ready[job["game_index"]] = job
                routes.append((route,worker))
                if progress:
                    progress({**job,"execution_route":route,"worker_name":worker},result,False)
            if len(ready) < len(jobs):
                time.sleep(.05)
    except BaseException:
        pool.stop.set()
        raise
    finally:
        broker.end()
    pool.stats = {"workers":pool.workers,"threads_per_worker":pool.threads,"cached_games":cached,
                  "submitted_games":len(todo),"remote_games":sum(r=="remote" for r,w in routes),
                  "local_games":sum(r=="local" for r,w in routes),
                  "remote_workers":sorted({w for r,w in routes if r=="remote"}),
                  "validation_seconds":validation,"wall_seconds":time.monotonic()-started,
                  "expired_leases":broker.expired,"refused_results":broker.refused}
    for index in sorted(ready):
        job = ready[index]
        folder = Path(job["folder"])
        manifest = json.loads((folder/"result.json").read_text())
        if file_hash(folder/"samples.npz") != manifest["samples_sha256"] or file_hash(folder/"record.json") != manifest["record_sha256"]:
            raise ValueError("Worker result changed after validation")
        yield {**json.loads((folder/"record.json").read_text()),
               "samples":read_shard(folder/"samples.npz",job["provenance"])}
