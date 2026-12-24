"""Durable, protocol-isolated ratings using the pinned zero-core Elo fitter.

Kept outside the fingerprinted engine/trainer packages: adding a rating service
does not change a training run's weights, optimizer, replay or provenance.
"""
from contextlib import contextmanager, ExitStack
import ast
from datetime import datetime, timezone
import hashlib
import inspect
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile

from scripts.farm_io import atomic_json, _replace_with_retry

ANCHOR = "random"
MIN_BEST_GAMES = 32


def compatible_evaluator_source(source_sha):
    current = Path(__file__).with_name("evaluate_strength.py")
    if source_sha == file_sha(current):
        return True
    if not isinstance(source_sha,str) or not re.fullmatch(r"[a-f0-9]{64}",source_sha):
        return False
    archived = Path(__file__).resolve().parents[1] / "research/elo/sources" / (source_sha + ".py")
    if not archived.is_file() or file_sha(archived) != source_sha:
        return False
    def behavior(path):
        module = ast.parse(path.read_text(encoding="utf-8"))
        return {n.name:ast.dump(n,include_attributes=False) for n in module.body
                if isinstance(n,ast.FunctionDef) and n.name in {"play_pair","evaluator","initialize"}}
    before,after = behavior(archived),behavior(current)
    return len(before)==3 and before==after


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def file_sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def protocol_for(info, simulations):
    from scripts.evaluate_strength import play_pair
    if simulations < 1:
        raise ValueError("simulations must be positive")
    return {"version": 1, "provenance": {k: v for k, v in info["provenance"].items() if k != "farm"},
            "simulations": simulations, "max_decisions": 1600, "temperature": 0,
            "anchor": ANCHOR, "anchor_elo": 1000, "anchor_policy": "uniform legal actions, no search",
            "pairing": "same seed, candidate in each seat; complete pairs only",
            "play_pair_sha256": hashlib.sha256(inspect.getsource(play_pair).encode()).hexdigest()}


@contextmanager
def ladder_lock(run):
    from scripts.train_headless import run_lock
    stack = ExitStack()
    try:
        stack.enter_context(run_lock(Path(run) / "elo"))
    except RuntimeError:
        stack.close()
        raise RuntimeError("Another Elo tracker holds this run. Stop that tracker before starting another.") from None
    with stack:
        yield


def _copy_atomic(source, target):
    target = Path(target)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".best-", suffix=".tmp", delete=False) as output:
            temporary = Path(output.name)
            with Path(source).open("rb") as original:
                shutil.copyfileobj(original, output)
            output.flush()
            os.fsync(output.fileno())
        _replace_with_retry(temporary, target, 5)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def read_ladder(run):
    """Read only atomically published dashboard data; no model imports or writes."""
    root = Path(run) / "elo"
    try:
        active = json.loads((root / "active.json").read_text(encoding="utf-8"))
        pool = active["pool"]
        if not re.fullmatch(r"sims-[1-9][0-9]*-[a-f0-9]{12}", pool):
            raise ValueError("Invalid Elo pool")
        data = json.loads((root / pool / "ratings.json").read_text(encoding="utf-8"))
        if data["pool"] != pool:
            raise ValueError("Elo pool mismatch")
        try:
            data["tracker"] = json.loads((root / "tracker.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data["tracker"] = None
        return data
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"error": f"Elo data unavailable: {error}"}


class Ladder:
    def __init__(self, run, info, simulations=16):
        self.run = Path(run).resolve()
        self.protocol = protocol_for(info, simulations)
        self.pool = f"sims-{simulations}-{digest(self.protocol)[:12]}"
        self.folder = self.run / "elo" / self.pool
        self.folder.mkdir(parents=True, exist_ok=True)
        state_file = self.folder / "state.json"
        self.state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {
            "version": 1, "protocol": self.protocol, "models": {}, "matches": {}, "batches": {},
            "best_history": [], "last_evaluated_iteration": 0, "pending_batch": None}
        if self.state["protocol"] != self.protocol or self.state["version"] != 1:
            raise ValueError("Elo protocol changed; use a separate pool")
        self.register(info)

    def register(self, info):
        if protocol_for(info, self.protocol["simulations"]) != self.protocol:
            raise ValueError("Cannot mix checkpoint engine, deck, search or runtime settings in an Elo pool")
        iteration = info["iteration"]
        name = f"iter_{iteration:04d}"
        expected = (self.run / "models" / f"{name}.pt").resolve()
        if iteration < 1 or Path(info["path"]).resolve() != expected:
            raise ValueError("Elo checkpoints must be immutable numbered models in this run")
        previous = self.state["models"].get(name)
        if previous and previous["sha256"] != info["sha256"]:
            raise ValueError("A numbered checkpoint changed after it was rated")
        self.state["models"][name] = info
        return name

    def add_pair(self, record, candidate, opponent, *, replay=False, source=None):
        """Validate a seed pair, persist its trace, and count it at most once."""
        a = self.register(candidate)
        b = self.register(opponent) if opponent is not None else ANCHOR
        if a == b:
            raise ValueError("A checkpoint cannot play itself in the Elo ladder")
        games = record["games"]
        if len(games) != 2 or [g["network_seat"] for g in games] != [0, 1]:
            raise ValueError("An Elo record must contain both candidate seats exactly once")
        seed = record["seed"]
        if not isinstance(seed, int) or any(g["seed"] != seed for g in games):
            raise ValueError("Pair seeds differ")
        statuses = [g["status"] for g in games]
        if any(s not in {"completed", "failed", "truncated", "aborted", "deferred"} for s in statuses):
            raise ValueError("Unknown game status")
        scores = []
        for g in games:
            if g["status"] != "completed":
                continue
            outcome = g["outcome"]
            if len(outcome) != 2 or any(not math.isfinite(v) or v not in (0, .5, 1) for v in outcome) or sum(outcome) != 1:
                raise ValueError("Invalid terminal result")
            scores.append(outcome[g["network_seat"]])
            if replay:
                from riftbound_zero.game import Game
                game = Game(seed=seed, config=self.protocol["provenance"]["game_config"])
                for step in g["trace"]:
                    if game.to_move != step["player"] or step["action"] not in game.legal():
                        raise ValueError("Illegal imported replay")
                    if list(game.step(step["action"])) != step["chance"]:
                        raise ValueError("Imported replay chance keys differ")
                if not game.over or game.result() != outcome or game.aborted or game.deferred:
                    raise ValueError("Imported replay terminal result differs")
        complete = statuses == ["completed", "completed"]
        if not complete:
            scores = []
        if a > b:
            a, b = b, a
            scores = [1 - v for v in reversed(scores)]
        key = digest([a, b, seed])
        counted = {"a": a, "b": b, "seed": seed, "scores": scores, "complete": complete}
        previous = self.state["matches"].get(key)
        if previous:
            if any(previous[k] != v for k, v in counted.items()):
                raise ValueError("Conflicting results for an already recorded seed pair")
            return False
        atomic_json(self.folder / "matches" / f"{key}.json", {"source": source, "record": record})
        self.state["matches"][key] = {**counted, "source": source,
                                      "statuses": statuses, "record": f"matches/{key}.json"}
        return True

    def save(self):
        atomic_json(self.folder / "state.json", self.state)

    def publish(self):
        # This is Gregg's actual Bradley-Terry fit and weak Gaussian prior.
        from riftbound_zero.search import CORE_PIN  # sets the pinned zero import path
        from zero import elo
        results = {"anchor": ANCHOR, "pairs": {}}
        complete = [m for m in self.state["matches"].values() if m["complete"]]
        connected = {ANCHOR}
        while True:
            before = len(connected)
            for m in complete:
                if m["a"] in connected or m["b"] in connected:
                    connected.update((m["a"], m["b"]))
            if len(connected) == before:
                break
        for m in complete:
            if m["a"] in connected:
                elo.add(results, m["a"], m["b"], sum(m["scores"]), 2)
        fitted = elo.fit(results)
        rows = {}
        for name, (rating, se, games) in fitted.items():
            info = self.state["models"].get(name)
            rows[name] = {"name": name, "elo": round(rating, 1), "se": round(se, 1), "games": games,
                          "interval95": [round(rating - 1.96 * se, 1), round(rating + 1.96 * se, 1)],
                          "iteration": info["iteration"] if info else None,
                          "checkpoint": f"models/{name}.pt" if info else None,
                          "sha256": info["sha256"] if info else None,
                          "eligible": bool(info and games >= MIN_BEST_GAMES)}
        checkpoints = sorted((r for r in rows.values() if r["iteration"] is not None), key=lambda r: r["iteration"])
        eligible = [r for r in checkpoints if r["eligible"]]
        best = max(eligible, key=lambda r: (r["elo"], -r["se"], -r["iteration"])) if eligible else None
        if best and (not self.state["best_history"] or self.state["best_history"][-1]["name"] != best["name"]):
            self.state["best_history"].append({**best, "at": now()})
        updated = now()
        self.save()  # ledger first; every derived file is recoverable by refitting
        data = {"version": 1, "pool": self.pool, "protocol": self.protocol, "updated": updated,
                "fitter": f"zero.elo.fit @ {CORE_PIN}", "anchor": ANCHOR, "anchor_elo": 1000,
                "ratings": rows, "checkpoints": checkpoints, "best": best,
                "best_history": self.state["best_history"], "min_best_games": MIN_BEST_GAMES,
                "complete_pairs": len(complete), "total_games": 2 * len(complete),
                "excluded_pairs": len(self.state["matches"]) - len(complete),
                "unanchored_checkpoints": sorted(set(self.state["models"]) - connected),
                "last_evaluated_iteration": self.state["last_evaluated_iteration"],
                "pending_batch": self.state["pending_batch"],
                "uncertainty_note": "Approximate model-based 95% intervals from zero-core; paired games can be correlated. Best means highest point estimate among anchor-connected models with at least 32 games, not a proven winner or human Elo."}
        atomic_json(self.folder / "results.json", results)
        atomic_json(self.folder / "ratings.json", data)
        index_file = self.run / "models" / "index.json"
        try:
            old_index = json.loads(index_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old_index = {}
        if best:
            source = self.run / best["checkpoint"]
            previous = self.folder / "best.json"
            old_best = json.loads(previous.read_text(encoding="utf-8")) if previous.exists() else {}
            if not (self.folder / "best.pt").exists() or old_best.get("sha256") != best["sha256"]:
                if file_sha(source) != best["sha256"]:
                    raise ValueError("The best checkpoint changed before publication")
                _copy_atomic(source, self.folder / "best.pt")
                atomic_json(previous, best)
            if not (self.run / "models/best.pt").exists() or (old_index.get("best") or {}).get("sha256") != best["sha256"]:
                if file_sha(source) != best["sha256"]:
                    raise ValueError("The best checkpoint changed before publication")
                _copy_atomic(source, self.run / "models/best.pt")
        elif (old_index.get("best") and old_index.get("pool", "").startswith("sims-")
              and (self.run / "models/best.pt").exists()):
            # Clear only the generated alias when no model qualifies in the
            # active pool. Numbered checkpoints and old pools stay intact.
            (self.run / "models/best.pt").unlink()
        atomic_json(index_file, {"pool": self.pool, "best": best, "checkpoints": checkpoints, "updated": updated})
        atomic_json(self.run / "elo/active.json", {"pool": self.pool, "updated": updated})
        return data

    def import_evaluation(self, folder):
        from scripts.evaluate_strength import input_model
        folder = Path(folder).resolve()
        plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
        if (plan["simulations"] != self.protocol["simulations"] or plan["max_decisions"] != self.protocol["max_decisions"]
                or plan["game_config"] != self.protocol["provenance"]["game_config"]
                or not compatible_evaluator_source(plan["evaluation_source_sha256"])):
            raise ValueError("Imported evaluation search settings or evaluator source differ")
        candidate = input_model(plan["candidate"]["path"])
        if candidate["sha256"] != plan["candidate"]["sha256"]:
            raise ValueError("Imported candidate hash differs")
        self.register(candidate)
        opponents = {}
        for label, info in plan["opponents"].items():
            opponents[label] = input_model(info["path"]) if info else None
            if info and opponents[label]["sha256"] != info["sha256"]:
                raise ValueError("Imported opponent hash differs")
        added = 0
        seen = set()
        for path in sorted((folder / "pairs").glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            label, pair, seed = record["opponent"], record["pair"], record["seed"]
            if label not in opponents or not 0 <= pair < plan["pairs_per_opponent"] or seed != plan["seed_start"] + pair or (label, pair) in seen:
                raise ValueError("Imported pair is outside its frozen plan or duplicated")
            seen.add((label, pair))
            added += self.add_pair(record, candidate, opponents[label], replay=True, source=str(folder))
        if len(seen) == plan["pairs_per_opponent"] * len(opponents):
            self.state["last_evaluated_iteration"] = max(self.state["last_evaluated_iteration"], candidate["iteration"])
        return added
