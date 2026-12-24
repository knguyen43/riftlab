"""Central optimization and checkpointing with replay-validated parallel self-play.

The orchestration follows the frozen reference trainer. Its rules, search,
network, optimizer and target functions are imported unchanged. The farm adds
execution provenance, durable jobs and deterministic assembly of worker output.
"""
import copy
import importlib
import json
from pathlib import Path
import random
import time
import traceback

import numpy as np
import torch

from riftbound_zero.network import Evaluator, load_checkpoint, make_network, save_checkpoint
from riftbound_zero.search import verify_core_pin
from riftbound_zero.train import (BACKEND, TrainingConfig, _atomic_json, _append_json, _canonical,
                                 _latest_checkpoint, _utc, _episode_record, optimize, evaluate,
                                 write_shard, read_shard)
from .pool import SelfPlayPool, file_hash, prune_committed_cache
from .provenance import provenance_for
from riftbound_zero.train import provenance_for as reference_provenance


def resolve_initialization(run, source, module, game_config):
    """Optional compatible weights only; optimizer and replay start fresh."""
    path = Path(run).resolve() / "farm-init.json"
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if source is not None and Path(source).resolve() != Path(existing["source"]).resolve():
            raise ValueError("Run already has a different initialization source")
        return existing
    if source is None:
        return None
    run = Path(run).resolve()
    if (run / "config.json").exists():
        raise ValueError("--init-from only applies when creating a fresh farm run")
    source = Path(source).resolve()
    if source.is_dir():
        saved = json.loads((source / "summary.json").read_text(encoding="utf-8"))
        if not saved.get("latest_checkpoint"):
            raise ValueError("Initialization run has no committed checkpoint")
        checkpoint = (source / saved["latest_checkpoint"]).resolve()
        if not checkpoint.is_relative_to(source / "models"):
            raise ValueError("Invalid initialization checkpoint path")
    else:
        checkpoint = source
    model, payload = load_checkpoint(checkpoint)
    expected = reference_provenance(module, game_config)
    actual = dict(payload["provenance"])
    actual.pop("farm", None)
    if actual != expected:
        raise ValueError("Initialization engine, search, training or feature provenance differs")
    record = {"source": str(source), "checkpoint": str(checkpoint), "sha256": file_hash(checkpoint),
              "source_iteration": payload["iteration"], "optimizer": "fresh", "replay": "empty"}
    run.mkdir(parents=True, exist_ok=True)
    _atomic_json(path, record)
    return record


def _train_run(run: Path | str, cfg: TrainingConfig, *, engine_module="riftbound_zero.game", game_config=None,
              workers=2, pool=None, progress=print, init_from=None):
    """Create or strictly resume a run; return real measured summary artifacts."""
    cfg.validate()
    verify_core_pin()
    run = Path(run).resolve()
    game_config = game_config or {}
    module = importlib.import_module(engine_module) if isinstance(engine_module, str) else engine_module
    factory = module.Game
    provenance = provenance_for(module, game_config)
    initialization = resolve_initialization(run, init_from, module, game_config)
    saved_config = {"format": "riftbound-zero-reference-run", "version": 1, "training": cfg.identity(),
                    "provenance": provenance, "initialization": initialization}
    run.mkdir(parents=True, exist_ok=True)
    config_path = run / "config.json"
    if config_path.exists():
        if json.loads(config_path.read_text(encoding="utf-8")) != saved_config:
            raise ValueError("Run config/provenance differs. Start a new run rather than resuming incompatible data.")
    else:
        _atomic_json(config_path, saved_config)
    torch.set_num_threads(cfg.torch_threads)
    torch.use_deterministic_algorithms(True)
    random.seed(cfg.seed)
    np_rng = np.random.default_rng(cfg.seed)
    latest = _latest_checkpoint(run)
    if latest:
        model, payload = load_checkpoint(latest, provenance=provenance)
        start_iteration = payload["iteration"] + 1
    else:
        if initialization:
            source, _ = load_checkpoint(initialization["checkpoint"])
            if file_hash(initialization["checkpoint"]) != initialization["sha256"]:
                raise ValueError("Initialization checkpoint changed")
            model = make_network(hidden=cfg.hidden, blocks=cfg.blocks, seed=cfg.seed)
            model.load_state_dict(source.state_dict(), strict=True)
        else:
            model = make_network(hidden=cfg.hidden, blocks=cfg.blocks, seed=cfg.seed)
        payload, start_iteration = {}, 1
    prune_committed_cache(run, start_iteration - 1)
    optimizer = torch.optim.AdamW(model.parameters(), lr=cfg.learning_rate, weight_decay=1e-4)
    if payload.get("optimizer") is not None:
        optimizer.load_state_dict(payload["optimizer"])
    if payload.get("rng_state"):
        state = payload["rng_state"]
        random.setstate(state["python"])
        np_rng.bit_generator.state = state["numpy"]
        torch.set_rng_state(state["torch"])
    started, deadline = time.monotonic(), time.monotonic() + cfg.time_limit
    metrics_path = run / "metrics.jsonl"
    previous_metrics = []
    if metrics_path.exists():
        previous_metrics = [json.loads(line) for line in metrics_path.read_text(encoding="utf-8").splitlines() if line]
    # Recover a committed checkpoint's last metrics after interruption between
    # its atomic rename and the metrics append.
    recovered = payload.get("extra", {}).get("metrics")
    if recovered and all(m["iteration"] != recovered["iteration"] for m in previous_metrics):
        _append_json(metrics_path, recovered)
        previous_metrics.append(recovered)
    summary = {
        "format": "riftbound-zero-reference-summary", "version": 1, "backend": BACKEND,
        "started_at": _utc(), "status": "running", "provenance": provenance,
        "requested_iterations": cfg.iterations, "resumed_from": start_iteration - 1,
        "latest_iteration": start_iteration - 1,
        "latest_checkpoint": str(latest.relative_to(run)).replace("\\", "/") if latest else None,
        "metrics": previous_metrics,
        "farm": {"backend": "local-spawn-process-pool", "workers": pool.workers,
                 "threads_per_worker": pool.threads, "remote_enabled": pool.broker is not None,
                 "validation": "every returned game replayed"},
        "initialization": initialization,
        "limitations": ["CPU reference backend; no native batched driver", "Finite-budget sampled hidden-world MCTS",
                        "Playing strength is unproven; this is an engine/training smoke run"],
    }
    _atomic_json(run / "summary.json", summary)
    try:
        for iteration in range(start_iteration, cfg.iterations + 1):
            if time.monotonic() >= deadline:
                summary["status"] = "time_limit"
                break
            iteration_start, rows, games = time.monotonic(), [], []
            records_path = run / "records" / f"iter_{iteration:04d}.jsonl"
            records_path.parent.mkdir(parents=True, exist_ok=True)
            # An interrupted uncommitted iteration is regenerated from its seed,
            # so its own temporary game records may be replaced.
            records_path.write_text("", encoding="utf-8")
            evaluator = Evaluator(model)
            job_folder = run / "farm" / f"iter_{iteration:04d}"
            jobs = pool.jobs(job_folder, model, cfg, module.__name__, game_config, provenance, iteration, deadline)
            finished_games, pending_samples, remote_finished = 0, 0, 0
            def on_game(job, result, cached):
                nonlocal finished_games, pending_samples, remote_finished
                finished_games += 1
                remote_finished += int(job.get("execution_route") == "remote")
                pending_samples += len(result["samples"])
                _atomic_json(run / "farm" / "progress.json", {
                    "iteration": iteration, "games_recorded": finished_games,
                    "planned_games": cfg.games, "last_status": result["status"],
                    "last_decisions": result["decisions"], "samples": pending_samples,
                    "workers": pool.workers, "updated_at": _utc()})
                progress(_canonical({"phase": "selfplay", "iteration": iteration,
                    "game": job["game_index"] + 1, "completed_jobs": finished_games,
                    "status": result["status"], "decisions": result["decisions"],
                    "samples": pending_samples, "cached": cached, "workers": pool.workers,
                    "remote_games": remote_finished}), flush=True)
            for result in pool.collect(jobs, on_game):
                games.append(result)
                rows.extend(result["samples"])
                _append_json(records_path, _episode_record(result))
            counts = {status: sum(g["status"] == status for g in games)
                      for status in ("completed", "truncated", "failed", "aborted", "deferred")}
            selfplay = {"planned_games": cfg.games, "attempted_games": len(games), **counts,
                        "new_samples": len(rows), "decisions": sum(g["decisions"] for g in games),
                        "pool": dict(pool.stats)}
            if counts["failed"] or counts["aborted"] or counts["deferred"]:
                bad = counts["failed"] + counts["aborted"] + counts["deferred"]
                if bad / max(1, len(games)) > cfg.failure_tolerance:
                    summary["last_selfplay"] = selfplay
                    raise RuntimeError("Engine failure/unsupported-game tolerance exceeded; refusing to train this iteration")
            if not rows or time.monotonic() >= deadline:
                summary["last_selfplay"] = selfplay
                summary["status"] = "time_limit" if time.monotonic() >= deadline else "no_completed_games"
                break
            shard_path = run / "data" / f"iter_{iteration:04d}.npz"
            write_shard(shard_path, rows, provenance)
            replay = []
            for old in range(max(1, iteration - cfg.replay_iterations + 1), iteration + 1):
                path = run / "data" / f"iter_{old:04d}.npz"
                if path.exists():
                    replay.extend(read_shard(path, provenance))
            previous_model = copy.deepcopy(model).eval()
            trained = optimize(model, optimizer, replay, steps=cfg.train_steps, batch_size=cfg.batch_size,
                               rng=np_rng, deadline=deadline)
            if not trained["steps"]:
                summary["status"], summary["last_selfplay"] = "time_limit", selfplay
                break
            progress(_canonical({"phase": "train", "iteration": iteration, **trained}), flush=True)
            eval_seed = cfg.seed + 9_000_000_000
            evaluation = evaluate(factory, Evaluator(model), pairs=cfg.evaluate_games // 2, seed=eval_seed,
                                  simulations=cfg.evaluate_simulations, max_decisions=cfg.max_decisions,
                                  game_config=game_config, deadline=deadline)
            (run / "eval").mkdir(parents=True, exist_ok=True)
            _atomic_json(run / "eval" / f"iter_{iteration:04d}-random.json", evaluation)
            public_eval = {k: v for k, v in evaluation.items() if k != "records"}
            previous = evaluate(factory, Evaluator(model), pairs=cfg.evaluate_previous_games // 2,
                                seed=eval_seed + 1_000_000, simulations=cfg.evaluate_simulations,
                                max_decisions=cfg.max_decisions, game_config=game_config,
                                opponent=Evaluator(previous_model), deadline=deadline)
            previous["opponent"] = (f"iteration_{iteration - 1:04d}" if iteration > 1 else
                                    "initialization_checkpoint" if initialization else "initial_untrained_network")
            _atomic_json(run / "eval" / f"iter_{iteration:04d}-previous.json", previous)
            public_previous = {k: v for k, v in previous.items() if k != "records"}
            if any(e["failed_games"] or e["aborted_games"] for e in (evaluation, previous)):
                raise RuntimeError("Evaluation hit a rules-engine failure; refusing to commit this checkpoint")
            status = "complete" if (trained["steps"] == cfg.train_steps and
                     evaluation["attempted_games"] == cfg.evaluate_games and
                     previous["attempted_games"] == cfg.evaluate_previous_games) else "time_limit"
            metric = {"iteration": iteration, "at": _utc(), "backend": BACKEND, "status": status,
                      "selfplay": selfplay, "training": trained, "evaluation_random": public_eval,
                      "evaluation_previous": public_previous,
                      "seconds": time.monotonic() - iteration_start}
            checkpoint = run / "models" / f"iter_{iteration:04d}.pt"
            save_checkpoint(checkpoint, model, provenance=provenance, iteration=iteration, optimizer=optimizer,
                            rng_state={"python": random.getstate(), "numpy": np_rng.bit_generator.state,
                                       "torch": torch.get_rng_state()}, extra={"metrics": metric})
            _append_json(metrics_path, metric)
            summary["metrics"].append(metric)
            summary["latest_iteration"] = iteration
            summary["latest_checkpoint"] = str(checkpoint.relative_to(run)).replace("\\", "/")
            summary["status"] = "running" if status == "complete" else "time_limit"
            _atomic_json(run / "summary.json", summary)
            prune_committed_cache(run, iteration)
            progress(_canonical({"phase": "evaluation", "iteration": iteration, **public_eval}), flush=True)
            if status != "complete":
                break
        else:
            summary["status"] = "complete"
        if summary["status"] == "running":
            summary["status"] = "complete"
    except KeyboardInterrupt:
        summary["status"] = "interrupted"
        raise
    except Exception as error:
        summary["status"] = "failed"
        summary["error"] = f"{type(error).__name__}: {error}"
        summary["traceback"] = traceback.format_exc()
        raise
    finally:
        summary["finished_at"] = _utc()
        summary["elapsed_seconds"] = time.monotonic() - started
        summary["trained"] = summary["latest_checkpoint"] is not None
        _atomic_json(run / "summary.json", summary)
    return summary


def train_run(run, cfg, *, workers=2, pool=None, **kwargs):
    """Keep worker lifetime scoped even if initialization or config checks fail."""
    if pool is not None:
        return _train_run(run, cfg, workers=workers, pool=pool, **kwargs)
    with SelfPlayPool(workers=workers, threads=cfg.torch_threads) as owned:
        return _train_run(run, cfg, workers=workers, pool=owned, **kwargs)

