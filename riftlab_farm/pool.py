"""Spawned CPU workers with fixed weights, durable results and replay validation.

Only the coordinator writes run metrics and checkpoints. Worker result files are
private to a deterministic job. A manifest is the last atomic write, so a killed
worker cannot publish half a result. Completed jobs can be reused on restart.
"""
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import importlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import signal
import time

import numpy as np
import torch

from riftbound_zero.network import Evaluator, load_checkpoint, save_checkpoint
from riftbound_zero.search import SearchDeadline, verify_core_pin
from riftbound_zero.train import (_atomic_json, _canonical, _episode_record, episode,
                                 read_shard, write_shard)
from .provenance import provenance_for

_STOP = None
_MODEL = None
_MODEL_KEY = None


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def model_hash(model):
    digest = hashlib.sha256(_canonical(model.config).encode())
    for name, value in sorted(model.state_dict().items()):
        data = value.detach().cpu().contiguous().numpy()
        digest.update(name.encode())
        digest.update(str(data.dtype).encode())
        digest.update(_canonical(list(data.shape)).encode())
        digest.update(data.tobytes())
    return digest.hexdigest()


def _initialize(stop, threads):
    global _STOP
    _STOP = stop
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    torch.set_num_threads(threads)
    torch.use_deterministic_algorithms(True)
    verify_core_pin()


class _MeasuredEvaluator:
    def __init__(self, model):
        self.evaluate = Evaluator(model)
        self.calls, self.seconds = 0, 0.0

    def __call__(self, *args):
        if _STOP is not None and _STOP.is_set():
            raise SearchDeadline("Worker stopped by coordinator")
        start = time.monotonic()
        result = self.evaluate(*args)
        self.calls += 1
        self.seconds += time.monotonic() - start
        return result


def _play(job):
    global _MODEL, _MODEL_KEY
    started = time.monotonic()
    module = importlib.import_module(job["engine_module"])
    if provenance_for(module, job["game_config"]) != job["provenance"]:
        raise ValueError("Worker source/engine provenance differs from the job")
    if file_hash(job["checkpoint"]) != job["checkpoint_sha256"]:
        raise ValueError("Worker received a changed input checkpoint")
    key = (job["model_sha256"], _canonical(job["provenance"]))
    if _MODEL_KEY != key:
        _MODEL, payload = load_checkpoint(job["checkpoint"], provenance=job["provenance"])
        if model_hash(_MODEL) != job["model_sha256"]:
            raise ValueError("Worker checkpoint weights do not match the fixed iteration")
        for probe in payload.get("extra", {}).get("inference_probe", []):
            actual = Evaluator(_MODEL)(np.asarray(probe["x"],np.float32),probe["legal"],2)
            for result, expected in zip(actual, (probe["policy"],probe["value"],probe["margin"])):
                if not np.allclose(result,expected,atol=2e-5,rtol=1e-4):
                    raise ValueError("Worker inference self-test differs from coordinator")
        _MODEL_KEY = key
    evaluator = _MeasuredEvaluator(_MODEL)
    result = episode(module.Game, evaluator, seed=job["seed"], simulations=job["simulations"],
                     max_decisions=job["max_decisions"], deadline=job["deadline"],
                     temperature_decisions=job["temperature_decisions"], game_config=job["game_config"])
    record = _episode_record(result)
    record["farm"] = {"job_id": job["job_id"], "game_index": job["game_index"],
                      "worker": job.get("worker_name", "local"),
                      "model_sha256": job["model_sha256"], "pid": os.getpid(),
                      "inference_calls": evaluator.calls, "inference_seconds": evaluator.seconds}
    folder = Path(job["folder"])
    folder.mkdir(parents=True, exist_ok=True)
    write_shard(folder / "samples.npz", result["samples"], job["provenance"])
    _atomic_json(folder / "record.json", record)
    manifest = {"format": "riftlab-farm-result", "version": 1, "job_id": job["job_id"],
                "model_sha256": job["model_sha256"], "seed": job["seed"],
                "record_sha256": file_hash(folder / "record.json"),
                "samples_sha256": file_hash(folder / "samples.npz"),
                "worker_seconds": time.monotonic() - started}
    _atomic_json(folder / "result.json", manifest)
    return manifest


def validate_result(job):
    """Check transport identity and replay every observation/action/outcome.

    A legal normalized policy is checked here; replay cannot certify that a
    worker actually ran the requested search. These are trusted local workers.
    """
    folder = Path(job["folder"])
    manifest = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    if (manifest.get("format"), manifest.get("version"), manifest.get("job_id"),
        manifest.get("model_sha256"), manifest.get("seed")) != (
            "riftlab-farm-result", 1, job["job_id"], job["model_sha256"], job["seed"]):
        raise ValueError("Worker result belongs to another job, seed or checkpoint")
    for filename, key in (("record.json", "record_sha256"), ("samples.npz", "samples_sha256")):
        if file_hash(folder / filename) != manifest[key]:
            raise ValueError(f"Worker result hash mismatch: {filename}")
    record = json.loads((folder / "record.json").read_text(encoding="utf-8"))
    rows = read_shard(folder / "samples.npz", job["provenance"])
    if (record["seed"] != job["seed"] or record["farm"]["job_id"] != job["job_id"] or
            record["farm"]["model_sha256"] != job["model_sha256"]):
        raise ValueError("Worker record identity mismatch")
    statuses = {"completed", "truncated", "failed", "aborted", "deferred"}
    if record["status"] not in statuses or record["decisions"] != len(record["trace"]):
        raise ValueError("Worker returned invalid status or decision count")
    complete = record["status"] == "completed"
    if len(rows) != (len(record["trace"]) if complete else 0):
        raise ValueError("Unfinished game has training rows or completed rows are missing")
    module = importlib.import_module(job["engine_module"])
    if provenance_for(module, job["game_config"]) != job["provenance"]:
        raise ValueError("Replay source/engine provenance differs from the job")
    game = module.Game(seed=job["seed"], config=job["game_config"])
    for index, step in enumerate(record["trace"]):
        if game.over or game.to_move != step["player"] or type(step["action"]) is not int or step["action"] not in game.legal():
            raise ValueError("Worker replay contains an illegal action or deciding seat")
        if complete:
            row = rows[index]
            if row["player"] != game.to_move or tuple(row["legal"]) != tuple(game.legal()):
                raise ValueError("Worker replay legal mask/player differs")
            if not np.array_equal(row["x"], game.encode(game.to_move)):
                raise ValueError("Worker replay observation differs")
            outcome = record["outcome"]
            expected = [outcome[game.to_move], outcome[1 - game.to_move]]
            if not np.array_equal(row["value"], np.asarray(expected, np.float32)):
                raise ValueError("Worker terminal training target differs")
        if list(game.step(step["action"])) != step["chance"]:
            raise ValueError("Worker replay chance/revelation keys differ")
    if complete:
        if not game.over or game.aborted or not np.array_equal(game.result(), record["outcome"]):
            raise ValueError("Worker completed game has no matching terminal outcome")
        if getattr(game, "termination_reason", None) != record["termination_reason"]:
            raise ValueError("Worker termination reason differs")
    elif record["outcome"] is not None:
        raise ValueError("Unfinished worker game has a terminal outcome")
    return {**record, "samples": rows}, manifest


class SelfPlayPool:
    """Persistent spawn workers; schedule concurrently, consume in seed order."""
    def __init__(self, workers=2, threads=1, broker=None):
        if type(workers) is not int or workers < (0 if broker else 1) or type(threads) is not int or threads < 1:
            raise ValueError("workers must be positive (or zero with a remote broker); threads must be positive")
        self.workers, self.threads = workers, threads
        self.broker = broker
        context = mp.get_context("spawn")
        self.stop = context.Event()
        self.executor = ProcessPoolExecutor(max_workers=max(1,workers), mp_context=context,
                                            initializer=_initialize, initargs=(self.stop, threads))
        self.stats = {}

    def __enter__(self):
        return self

    def __exit__(self, kind, value, trace):
        self.close(cancel=kind is not None)

    def close(self, cancel=False):
        if self.executor is not None:
            if cancel:
                self.stop.set()
            self.executor.shutdown(wait=True, cancel_futures=cancel)
            self.executor = None

    def jobs(self, folder, model, cfg, module_name, game_config, provenance, iteration, deadline):
        folder = Path(folder).resolve()
        folder.mkdir(parents=True, exist_ok=True)
        checkpoint = folder / "input.pt"
        weights = model_hash(model)
        factory = importlib.import_module(module_name).Game
        probes = []
        for seed in (cfg.seed, cfg.seed+1):
            game = factory(seed=seed, config=game_config)
            x, legal = game.encode(game.to_move), game.legal()
            policy, value, margin = Evaluator(model)(x,legal,2)
            probes.append({"x":x.tolist(),"legal":list(legal),"policy":policy.tolist(),
                           "value":value.tolist(),"margin":margin.tolist()})
        save_checkpoint(checkpoint, model, provenance=provenance, iteration=iteration - 1,
                        extra={"inference_probe":probes})
        checkpoint_sha = file_hash(checkpoint)
        jobs = []
        for index in range(cfg.games):
            identity = {"engine_module": module_name, "game_config": game_config, "provenance": provenance,
                        "model_sha256": weights, "seed": cfg.seed + iteration * 1_000_000 + index,
                        "game_index": index, "simulations": cfg.simulations,
                        "max_decisions": cfg.max_decisions, "temperature_decisions": cfg.temperature_decisions}
            jobs.append({**identity, "job_id": hashlib.sha256(_canonical(identity).encode()).hexdigest(),
                         "folder": str(folder / f"job_{index:04d}"), "checkpoint": str(checkpoint),
                         "checkpoint_sha256": checkpoint_sha, "deadline": deadline})
        return jobs

    def collect(self, jobs, progress=None):
        if self.broker is not None:
            from .distributed import collect
            yield from collect(self, jobs, progress)
            return
        started, validation_seconds = time.monotonic(), 0.0
        ready, pending, cached = {}, {}, 0
        # Cache reuse validates hashes and replays just as a fresh result does.
        for job in jobs:
            manifest = Path(job["folder"]) / "result.json"
            if manifest.exists():
                tick = time.monotonic()
                result, _ = validate_result(job)
                validation_seconds += time.monotonic() - tick
                if result["status"] == "completed":
                    ready[job["game_index"]] = job
                    cached += 1
                    if progress:
                        progress(job, result, True)
                    continue
                # A retry must not leave the preceding attempt's manifest live
                # while the worker replaces its data/record files.
                manifest.unlink()
            if job["deadline"] is None or time.monotonic() < job["deadline"]:
                pending[self.executor.submit(_play, job)] = job
        try:
            for future in as_completed(pending):
                job = pending[future]
                future.result()  # Surface a broken worker; never invent a result.
                tick = time.monotonic()
                result, _ = validate_result(job)
                validation_seconds += time.monotonic() - tick
                ready[job["game_index"]] = job
                if progress:
                    progress(job, result, False)
        except BaseException:
            self.stop.set()
            for future in pending:
                future.cancel()
            raise
        self.stats = {"workers": self.workers, "threads_per_worker": self.threads,
                      "cached_games": cached, "submitted_games": len(pending),
                      "validation_seconds": validation_seconds, "wall_seconds": time.monotonic() - started}
        # Loading in canonical order keeps training RNG/row selection independent
        # of worker scheduling. Hashes are checked again before reading the data.
        for index in sorted(ready):
            job = ready[index]
            folder = Path(job["folder"])
            manifest = json.loads((folder / "result.json").read_text())
            if file_hash(folder / "samples.npz") != manifest["samples_sha256"] or file_hash(folder / "record.json") != manifest["record_sha256"]:
                raise ValueError("Worker result changed after replay validation")
            record = json.loads((folder / "record.json").read_text())
            yield {**record, "samples": read_shard(folder / "samples.npz", job["provenance"])}


def prune_committed_cache(run, iteration):
    """Drop duplicate working data only after permanent artifacts are committed."""
    run = Path(run).resolve()
    if iteration < 1 or not all((run / folder / f"iter_{iteration:04d}{suffix}").is_file()
                                for folder, suffix in (("models", ".pt"), ("data", ".npz"), ("records", ".jsonl"))):
        return
    cache = (run / "farm" / f"iter_{iteration:04d}").resolve()
    if not cache.is_relative_to(run / "farm") or not cache.is_dir():
        return
    targets = [cache / "input.pt"]
    for folder in cache.glob("job_*"):
        if folder.is_dir():
            targets.extend(folder / name for name in ("samples.npz", "record.json"))
    for target in targets:
        resolved = target.resolve()
        if not resolved.is_relative_to(cache):
            raise ValueError("Worker cache path escapes its iteration directory")
        if target.is_file():
            target.unlink()
