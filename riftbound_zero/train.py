"""Bounded CPU AlphaZero-style self-play using real zero-core MCTS and Net.

This is the reference backend, not zero-core's native batched SearchDriver.
Every training target comes from a completed engine episode; capped/failed
games are recorded separately and never labelled as draws or trained on.
"""
from __future__ import annotations

import argparse
import copy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import random
import platform
import time
import traceback
from typing import Any, Callable

import numpy as np
import torch
import torch.nn.functional as F

from .network import Evaluator, load_checkpoint, make_network, save_checkpoint
from .search import CORE_PIN, NUM_ACTIONS, NUM_FEATURES, SearchDeadline, features_of, legal_of, search, verify_core_pin

ROOT = Path(__file__).resolve().parents[1]
BACKEND = "zero-core-python-reference-puct"


def _utc():
    return datetime.now(timezone.utc).isoformat()


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        temp.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def _append_json(path: Path, value):
    with path.open("a", encoding="utf-8") as stream:
        stream.write(_canonical(value) + "\n")
        stream.flush()


@dataclass
class TrainingConfig:
    iterations: int = 2
    games: int = 8
    simulations: int = 8
    evaluate_games: int = 8
    evaluate_previous_games: int = 4
    evaluate_simulations: int = 8
    max_decisions: int = 600
    train_steps: int = 16
    batch_size: int = 64
    hidden: int = 64
    blocks: int = 2
    learning_rate: float = 0.001
    replay_iterations: int = 3
    temperature_decisions: int = 40
    seed: int = 1
    time_limit: float = 180.0
    torch_threads: int = 1
    failure_tolerance: float = 0.0

    def validate(self):
        for name in ("iterations", "games", "simulations", "evaluate_simulations", "max_decisions",
                     "train_steps", "batch_size", "hidden", "replay_iterations", "torch_threads"):
            if not isinstance(getattr(self, name), int) or getattr(self, name) < 1:
                raise ValueError(f"{name} must be a positive integer")
        if any(v < 0 or v % 2 for v in (self.evaluate_games, self.evaluate_previous_games)):
            raise ValueError("Evaluation game counts must be zero or even for paired-seat games")
        if self.blocks < 0 or self.temperature_decisions < 0 or self.seed < 0 or self.hidden < 8:
            raise ValueError("Invalid network, temperature or seed setting")
        if self.time_limit <= 0 or not math.isfinite(self.time_limit):
            raise ValueError("time_limit must be positive and finite")
        if self.learning_rate <= 0 or not math.isfinite(self.learning_rate):
            raise ValueError("learning_rate must be positive and finite")
        if not 0 <= self.failure_tolerance <= 1:
            raise ValueError("failure_tolerance must be between zero and one")

    def identity(self):
        # A request for more total iterations or another time allowance may
        # resume the exact run; algorithm/data settings may not silently change.
        return {k: v for k, v in asdict(self).items() if k not in ("iterations", "time_limit")}


def provenance_for(engine_module, game_config):
    """Freeze source, deck, authoritative rules metadata and game settings."""
    explicit = getattr(engine_module, "TRAINING_PROVENANCE", {})
    package_path = Path(engine_module.__file__).resolve().parent
    engine_files = [p for p in package_path.glob("*.py")
                    if p.name not in {"search.py", "network.py", "train.py", "server.py", "__main__.py"}]
    source_hash = hashlib.sha256()
    for file in sorted(engine_files):
        source_hash.update(file.name.encode())
        source_hash.update(file.read_bytes())
    trainer_hash = hashlib.sha256()
    for name in ("search.py", "network.py", "train.py"):
        trainer_hash.update(name.encode())
        trainer_hash.update((Path(__file__).resolve().parent / name).read_bytes())
    card_path = ROOT / "src" / "cards.json"
    data = json.loads(card_path.read_text(encoding="utf-8"))
    return {
        "backend": BACKEND, "zero_core_revision": CORE_PIN,
        "feature_layout": {"revision": 4, "features": NUM_FEATURES, "actions": NUM_ACTIONS},
        "engine_module": engine_module.__name__, "engine_source_sha256": source_hash.hexdigest(),
        "training_source_sha256": trainer_hash.hexdigest(),
        "runtime": {"python": platform.python_version(), "torch": str(torch.__version__), "numpy": str(np.__version__)},
        "engine_version": getattr(engine_module, "ENGINE_VERSION", "source-hash-versioned"),
        "deck_sha256": hashlib.sha256(_canonical(data["deck"]).encode()).hexdigest(),
        "card_data_sha256": hashlib.sha256(card_path.read_bytes()).hexdigest(),
        "rules_metadata": data.get("metadata", {}), "engine_provenance": explicit,
        "game_config": game_config,
    }


def _terminal(game):
    if getattr(game, "aborted", False):
        return None, "aborted"
    if getattr(game, "deferred", False):
        return None, "deferred"
    outcome = np.asarray(game.result(), dtype=np.float64)
    if outcome.shape != (2,) or not np.isfinite(outcome).all() or (outcome < 0).any() or abs(outcome.sum() - 1) > 1e-6:
        raise ValueError("Engine terminal result must contain two finite probabilities summing to one")
    return outcome, "completed"


def episode(factory: Callable, evaluator, *, seed: int, simulations: int, max_decisions: int,
            deadline=None, temperature_decisions=40, network_seat=None, opponent=None, game_config=None):
    """Play one episode. Failed/truncated games return NO training rows.

    ``network_seat=None`` makes both seats self-play. Otherwise only the named
    network seat searches and ``opponent`` is uniform random or another model.
    """
    started = time.monotonic()
    rng = np.random.default_rng(seed)
    trace, pending = [], []
    game = None
    try:
        game = factory(seed=int(seed), config=game_config or {})
        for decision in range(max_decisions):
            if game.over:
                break
            if deadline is not None and time.monotonic() >= deadline:
                raise SearchDeadline("Episode time budget expired")
            player = game.to_move
            if player not in (0, 1):
                raise ValueError("Engine to_move must identify a deciding seat")
            actions = legal_of(game)
            searching = network_seat is None or player == network_seat or opponent is not None
            active_eval = evaluator if network_seat is None or player == network_seat else opponent
            if searching:
                result = search(game, active_eval, simulations=simulations,
                                seed=int(rng.integers(0, 2**63 - 1)), selfplay=network_seat is None,
                                deadline=deadline)
                action = result.choose(rng, 1.0 if network_seat is None and decision < temperature_decisions else 0.0)
                if network_seat is None:
                    pending.append({"x": features_of(game, player).copy(), "legal": result.actions,
                                    "policy": result.policy.copy(), "player": player})
            else:
                action = actions[int(rng.integers(len(actions)))]
            chance = list(game.step(int(action)))
            trace.append({"player": player, "action": int(action), "chance": [int(k) for k in chance]})
        if not game.over:
            status, outcome = "truncated", None
        else:
            outcome, status = _terminal(game)
        rows = []
        if status == "completed" and network_seat is None:
            for row in pending:
                me = row["player"]
                row["value"] = np.asarray([outcome[me], outcome[1 - me]], np.float32)
                rows.append(row)
        return {"seed": int(seed), "status": status, "decisions": len(trace),
                "outcome": outcome.tolist() if outcome is not None else None,
                "seconds": time.monotonic() - started, "trace": trace, "samples": rows,
                "termination_reason": getattr(game, "termination_reason", None)}
    except SearchDeadline as error:
        return {"seed": int(seed), "status": "truncated", "decisions": len(trace), "outcome": None,
                "seconds": time.monotonic() - started, "trace": trace, "samples": [], "error": str(error)}
    except Exception as error:
        return {"seed": int(seed), "status": "failed", "decisions": len(trace), "outcome": None,
                "seconds": time.monotonic() - started, "trace": trace, "samples": [],
                "error": f"{type(error).__name__}: {error}", "traceback": traceback.format_exc()}


def _episode_record(result):
    return {k: v for k, v in result.items() if k != "samples"}


def write_shard(path: Path, rows, provenance):
    """Compressed non-pickle arrays, sparse legal policy, exact terminal labels."""
    path.parent.mkdir(parents=True, exist_ok=True)
    offsets, action, policy = [0], [], []
    for row in rows:
        action.extend(row["legal"])
        policy.extend(row["policy"])
        offsets.append(len(action))
    arrays = {
        "features": np.stack([row["x"] for row in rows]) if rows else np.empty((0, NUM_FEATURES), np.float32),
        "offsets": np.asarray(offsets, np.int64), "actions": np.asarray(action, np.int32),
        "policy": np.asarray(policy, np.float32),
        "value": np.stack([row["value"] for row in rows]) if rows else np.empty((0, 2), np.float32),
        "player": np.asarray([row["player"] for row in rows], np.int8),
        "provenance": np.asarray(_canonical(provenance)),
    }
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        with temp.open("wb") as stream:
            np.savez_compressed(stream, **arrays)
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def read_shard(path: Path, provenance):
    with np.load(path, allow_pickle=False) as data:
        if str(data["provenance"].item()) != _canonical(provenance):
            raise ValueError(f"Training data provenance differs: {path.name}")
        x, z, players = data["features"], data["value"], data["player"]
        offsets, acts, pi = data["offsets"], data["actions"], data["policy"]
        if x.ndim != 2 or x.shape[1] != NUM_FEATURES or z.shape != (len(x), 2) or len(offsets) != len(x) + 1:
            raise ValueError("Invalid training shard dimensions")
        if not np.isfinite(x).all() or not np.isfinite(z).all() or not np.isfinite(pi).all():
            raise ValueError("Non-finite training shard")
        rows = []
        for index in range(len(x)):
            a, b = int(offsets[index]), int(offsets[index + 1])
            legal, policy = acts[a:b], pi[a:b]
            if not len(legal) or len(set(legal.tolist())) != len(legal) or (legal < 0).any() or (legal >= NUM_ACTIONS).any():
                raise ValueError("Invalid training shard legal mask")
            if (policy < 0).any() or abs(policy.sum() - 1) > 1e-5 or abs(z[index].sum() - 1) > 1e-5:
                raise ValueError("Invalid training target probabilities")
            rows.append({"x": x[index].copy(), "legal": tuple(int(v) for v in legal),
                         "policy": policy.copy(), "value": z[index].copy(), "player": int(players[index])})
        return rows


def optimize(model, optimizer, rows, *, steps, batch_size, rng, deadline=None):
    if not rows:
        return {"steps": 0, "samples": 0, "policy_loss": None, "value_loss": None, "total_loss": None}
    model.train()
    losses = []
    for _ in range(steps):
        if deadline is not None and time.monotonic() >= deadline:
            break
        batch = [rows[int(i)] for i in rng.integers(0, len(rows), size=min(batch_size, len(rows)))]
        x = torch.from_numpy(np.stack([row["x"] for row in batch]))
        z = torch.from_numpy(np.stack([row["value"] for row in batch]))
        target = torch.zeros((len(batch), NUM_ACTIONS), dtype=torch.float32)
        mask = torch.zeros((len(batch), NUM_ACTIONS), dtype=torch.bool)
        for i, row in enumerate(batch):
            target[i, list(row["legal"])] = torch.as_tensor(row["policy"])
            mask[i, list(row["legal"])] = True
        logits, value_logits, _margin = model(x, torch.full((len(batch),), 2, dtype=torch.long))
        policy_loss = -(target * F.log_softmax(logits.masked_fill(~mask, -1e9), dim=1)).sum(1).mean()
        value_loss = -(z * F.log_softmax(value_logits, dim=1)).sum(1).mean()
        loss = policy_loss + value_loss
        if not torch.isfinite(loss):
            raise ValueError("Non-finite training loss")
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        grad = torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0, error_if_nonfinite=True)
        optimizer.step()
        losses.append((float(policy_loss.detach()), float(value_loss.detach()), float(loss.detach()), float(grad)))
    model.eval()
    if not losses:
        return {"steps": 0, "samples": len(rows), "policy_loss": None, "value_loss": None, "total_loss": None}
    means = np.asarray(losses).mean(0).tolist()
    return {"steps": len(losses), "samples": len(rows), "policy_loss": means[0], "value_loss": means[1],
            "total_loss": means[2], "gradient_norm": means[3]}


def evaluate(factory, evaluator, *, pairs: int, seed: int, simulations: int, max_decisions: int,
             game_config=None, opponent=None, deadline=None):
    """Held-out seeds, both seat assignments; score only complete seed pairs."""
    records, pair_scores, used = [], [], []
    for pair in range(pairs):
        if deadline is not None and time.monotonic() >= deadline:
            break
        pair_seed = seed + pair
        results = []
        for seat in (0, 1):
            result = episode(factory, evaluator, seed=pair_seed, simulations=simulations,
                             max_decisions=max_decisions, deadline=deadline, temperature_decisions=0,
                             network_seat=seat, opponent=opponent, game_config=game_config)
            record = _episode_record(result)
            record["network_seat"] = seat
            records.append(record)
            results.append(result)
        if all(result["status"] == "completed" for result in results):
            scores = [results[seat]["outcome"][seat] for seat in (0, 1)]
            pair_scores.append(sum(scores) / 2)
            used.extend(scores)
    n = len(pair_scores)
    mean = sum(pair_scores) / n if n else None
    radius = math.sqrt(math.log(40) / (2 * n)) if n else None
    return {
        "planned_games": 2 * pairs, "attempted_games": len(records),
        "completed_games": sum(r["status"] == "completed" for r in records),
        "truncated_games": sum(r["status"] == "truncated" for r in records),
        "failed_games": sum(r["status"] == "failed" for r in records),
        "aborted_games": sum(r["status"] in ("aborted", "deferred") for r in records),
        "scored_games": len(used), "complete_seed_pairs": n,
        "wins": sum(v > 0.5 for v in used), "draws": sum(v == 0.5 for v in used),
        "losses": sum(v < 0.5 for v in used), "score_rate": mean,
        "confidence95": None if n == 0 else {
            "method": "Hoeffding bound on independent held-out seed-pair scores",
            "low": max(0.0, mean - radius), "high": min(1.0, mean + radius),
        },
        "seed_start": seed, "seed_count": pairs, "records": records,
    }


def _latest_checkpoint(run: Path):
    candidates = sorted((run / "models").glob("iter_*.pt"))
    return candidates[-1] if candidates else None


def train_run(run: Path | str, cfg: TrainingConfig, *, engine_module="riftbound_zero.game", game_config=None,
              progress=print):
    """Create or strictly resume a run; return real measured summary artifacts."""
    cfg.validate()
    verify_core_pin()
    run = Path(run).resolve()
    game_config = game_config or {}
    module = importlib.import_module(engine_module) if isinstance(engine_module, str) else engine_module
    factory = module.Game
    provenance = provenance_for(module, game_config)
    saved_config = {"format": "riftbound-zero-reference-run", "version": 1, "training": cfg.identity(),
                    "provenance": provenance}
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
        model = make_network(hidden=cfg.hidden, blocks=cfg.blocks, seed=cfg.seed)
        payload, start_iteration = {}, 1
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
            for game_index in range(cfg.games):
                if time.monotonic() >= deadline:
                    break
                game_seed = cfg.seed + iteration * 1_000_000 + game_index
                result = episode(factory, evaluator, seed=game_seed, simulations=cfg.simulations,
                                 max_decisions=cfg.max_decisions, deadline=deadline,
                                 temperature_decisions=cfg.temperature_decisions, game_config=game_config)
                games.append(result)
                rows.extend(result["samples"])
                _append_json(records_path, _episode_record(result))
                progress(_canonical({"phase": "selfplay", "iteration": iteration, "game": game_index + 1,
                                     "status": result["status"], "decisions": result["decisions"],
                                     "samples": len(rows)}), flush=True)
            counts = {status: sum(g["status"] == status for g in games)
                      for status in ("completed", "truncated", "failed", "aborted", "deferred")}
            selfplay = {"planned_games": cfg.games, "attempted_games": len(games), **counts,
                        "new_samples": len(rows), "decisions": sum(g["decisions"] for g in games)}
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
            previous["opponent"] = f"iteration_{iteration - 1:04d}" if iteration > 1 else "initial_untrained_network"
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
            progress(_canonical({"phase": "evaluation", "iteration": iteration, **public_eval}), flush=True)
            if status != "complete":
                break
        else:
            summary["status"] = "complete"
        if summary["status"] == "running":
            summary["status"] = "complete"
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


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--game-config", type=Path)
    parser.add_argument("--engine-module", default="riftbound_zero.game")
    defaults = TrainingConfig()
    for name, value in asdict(defaults).items():
        parser.add_argument("--" + name.replace("_", "-"), type=type(value), default=value)
    args = parser.parse_args(argv)
    config = TrainingConfig(**{name: getattr(args, name) for name in asdict(defaults)})
    game_config = json.loads(args.game_config.read_text(encoding="utf-8")) if args.game_config else {}
    summary = train_run(args.run, config, engine_module=args.engine_module, game_config=game_config)
    print(_canonical({"phase": "finished", "status": summary["status"],
                      "latest_iteration": summary["latest_iteration"],
                      "checkpoint": summary["latest_checkpoint"]}), flush=True)
    return 0 if summary["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(cli())
