"""Loopback-only research UI/API for the real rules engine and checkpoints."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import mimetypes
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import urlsplit, unquote
import uuid

import numpy as np
import torch

from . import game as game_module
from .game import Game, SOURCE, DEFINITIONS, ROOT, ENGINE_VERSION, RULES_VERSION, BOARD
from scripts.checkpoint_io import Evaluator, load_checkpoint, search
from .search import CORE_PIN, SearchDeadline
from .train import provenance_for

ABILITY_LABELS = {
    "fervent": "Irelia, Fervent · gain 1 Might", "legend_ready": "Blade Dancer · ready the chosen unit",
    "legend_conquer": "Blade Dancer · ready your legend", "temple": "Sunken Temple · draw a card",
    "peak": "Targon's Peak · ready runes at end of turn", "hall": "Abandoned Hall · give 1 Might",
    "peak_end": "Targon's Peak · ready up to 2 runes",
    "scuttle_play": "Scuttle Crab · draw a card", "scuttle_death": "Scuttle Crab · reveal and gain XP",
    "tideturner": "Tideturner · swap locations", "evelynn_hidden": "Evelynn · pull an enemy unit",
    "edge_hidden": "Edge of Night · attach to a unit", "vex_play": "Vex · stun the played unit",
    "good_stuff_play": "The Good Stuff · discard 1, then draw 3", "good_stuff_hold": "The Good Stuff · return to hand",
    "deploy_kill": "Deploy · kill this gear", "adaptatron": "Adaptatron · kill a gear, then buff", "equip": "Equip",
}


def human_label(game, label):
    for index in range(2):
        if game.fields[index]:
            label = label.replace(f"field{index}", f"{game.field_name(index)} ({index + 1})")
    for key in sorted(ABILITY_LABELS, key=len, reverse=True):
        label = label.replace(key, ABILITY_LABELS[key])
    return label


def action_label(game, action):
    if game.decision["kind"] != "payment":
        return human_label(game, game.action_label(action))
    plan = next(payload for a, _, payload in game.decision["options"] if a == action)
    if "type" in plan:
        return game.action_label(action)
    runes = game.runes[game.to_move]

    def amounts(domains):
        return " + ".join(f"{domains.count(d)} {d.title()}" for d in ("calm", "chaos") if d in domains) or "none"

    exhaust = amounts([runes[i]["domain"] for i in plan["exhaust"]])
    recycle = amounts([runes[i]["domain"] for i in plan["recycle"]])
    ready = amounts([r["domain"] for i, r in enumerate(runes)
                     if not r["exhausted"] and i not in plan["exhaust"] and i not in plan["recycle"]])
    text = f"Exhaust {exhaust} · recycle {recycle} · ready after: {ready}"
    pool = [f"{v} {key.title()}" for key, v in plan["pool_after"].items() if v]
    return text + (" · pool left: " + " + ".join(pool) if pool else "")


def decision_summary(game):
    d = game.decision
    ctx = d["context"]
    item = ctx.get("item") or next((e["item"] for e in ctx.get("then", []) if e.get("kind") == "finalize_item"), None)
    if item:
        title = ABILITY_LABELS.get(item["name"], item["name"])
        if d["kind"] == "cast_target":
            title += f" · target {len(item['targets']) + 1}"
            if item["name"] == "Defiant Dance":
                title += " (+2 Might)" if not item["targets"] else " (−2 Might)"
        if d["kind"] == "optional_cost":
            title += f" · pay {ctx['energy']} energy"
        return title
    if d["kind"] == "move_destination":
        return "Move " + game.name(ctx["first"])
    if d["kind"] == "move_group":
        return human_label(game, " + ".join(game.name(cid) for cid in ctx["ids"]) + " → " + ctx["destination"])
    if d["kind"] == "discard":
        return "The Good Stuff · discard 1, then draw 3"
    if d["kind"] == "predict":
        return "Abandon · inspect your top card"
    return None


class ModelStore:
    def __init__(self, run):
        self.run = Path(run).resolve()
        self.checkpoint, self.model, self.provenance = None, None, None
        self.lock = threading.RLock()

    def get(self):
        with self.lock:
            summary_file = self.run / "summary.json"
            if not summary_file.exists():
                raise ValueError("No training run is available yet")
            summary = json.loads(summary_file.read_text(encoding="utf-8"))
            relative = summary.get("latest_checkpoint")
            champion = None
            if "stability" in summary["provenance"]:
                from riftlab_stable.champion import read_champion, checkpoint as champion_checkpoint
                champion = read_champion(self.run)
                if not champion:
                    raise ValueError("The retained champion has not been initialized")
                champion_checkpoint(self.run, champion)
                relative = champion["checkpoint"]
            if not relative:
                raise ValueError("The first checkpoint has not been saved yet")
            checkpoint = (self.run / relative).resolve()
            if not checkpoint.is_relative_to(self.run / "models"):
                raise ValueError("Invalid checkpoint location")
            if checkpoint != self.checkpoint:
                config = summary["provenance"]["game_config"]
                expected = provenance_for(game_module, config)
                if "farm" in summary["provenance"]:
                    from riftlab_farm.provenance import provenance_for as farm_provenance
                    expected = farm_provenance(game_module, config)
                if "acceleration" in summary["provenance"]:
                    from riftlab_accel.runtime import provenance_for as accelerated_provenance
                    expected = accelerated_provenance(game_module, config, summary["provenance"]["acceleration"]["execution"])
                if "stability" in summary["provenance"]:
                    from riftlab_stable.runtime import provenance_for as stable_provenance
                    expected = stable_provenance(game_module,config,summary["provenance"]["acceleration"]["execution"],summary["provenance"]["stability"]["settings"])
                if "adaptive" in summary["provenance"]:
                    from riftlab_adaptive.runtime import provenance_for as adaptive_provenance
                    expected=adaptive_provenance(game_module,config,summary["provenance"]["acceleration"]["execution"],summary["provenance"]["stability"]["settings"],summary["provenance"]["adaptive"]["settings"])
                if "canonical" in summary["provenance"]:
                    from riftlab_canonical.runtime import provenance_for as canonical_provenance
                    saved=summary["provenance"]
                    expected=canonical_provenance(game_module,config,saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
                if "selection" in summary["provenance"]:
                    from riftlab_selection.runtime import provenance_for as selection_provenance
                    saved=summary["provenance"]
                    expected=selection_provenance(game_module,config,saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
                if "fastplay" in summary["provenance"]:
                    from riftlab_fastplay.runtime import provenance_for as fastplay_provenance
                    saved=summary["provenance"]
                    expected=fastplay_provenance(game_module,config,saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
                if "selfplay_noise" in summary["provenance"]:
                    from riftlab_noise.runtime import provenance_for as noise_provenance
                    saved=summary["provenance"]
                    expected=noise_provenance(game_module,config,saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"],noise_fraction=saved["selfplay_noise"]["fraction"])
                model, payload = load_checkpoint(checkpoint, provenance=expected)
                self.model, self.checkpoint, self.provenance = model, checkpoint, payload["provenance"]
            return Evaluator(self.model), {"run": self.run.name, "iteration": champion["iteration"] if champion else summary["latest_iteration"],
                "learner_iteration": summary["latest_iteration"], "selection": "retained champion" if champion else "latest learner",
                "checkpoint": relative, "engine": ENGINE_VERSION, "status": summary["status"]}


@dataclass
class GameRecord:
    game: Game
    human: int
    seed: int
    version: int = 0
    log: list = field(default_factory=list)
    actions: list = field(default_factory=list)
    lock: threading.RLock = field(default_factory=threading.RLock)
    last_search: dict | None = None
    model_info: dict | None = None
    evaluator: Evaluator | None = field(default=None, repr=False)
    model_provenance: dict | None = None

    def step(self, action):
        g, p = self.game, self.game.to_move
        action_turn = g.turn
        decision = g.decision
        label = g.action_label(action)
        payload = next(v for a, _, v in decision["options"] if a == action)
        kind = decision["kind"]
        if kind == "mulligan":
            label = f"Replaced {len(payload)} cards" if payload else "Kept all four cards"
        elif kind == "battlefield":
            label = "Selected a battlefield"
        elif kind == "predict":
            label = "Recycled the predicted card" if payload else "Kept the predicted card on top"
        elif kind in {"window", "priority"} and payload.get("type") == "hide":
            label = "Hid a card"
        elif kind == "payment":
            label = "Paid the chosen resource costs"
        g.step(action)
        self.version += 1
        self.actions.append(action)
        self.log.append({"seat": p, "turn": action_turn, "text": human_label(g, label)})
        self.last_search = None


def observation(record):
    g, viewer = record.game, record.human
    players = []
    for p in (0, 1):
        shown = []
        for cid, c in g.cards.items():
            if c["owner"] != p or c["zone"] in {"deck", "aside"}:
                continue
            public = c["zone"] in BOARD | {"champion", "trash", "banish", "chain"}
            known = public or p == viewer or viewer in c["known_to"] or (c["zone"].startswith("hidden") and g._look_hidden_until[viewer] == g.turn)
            if c["zone"] == "hand" and not known:
                continue
            if c["zone"].startswith("hidden") and not known:
                shown.append({"key": f"hidden-{p}-{c['zone'][-1]}", "owner": p, "zone": c["zone"], "id": None})
                continue
            shown.append({k: c[k] for k in ("key", "owner", "id", "zone", "exhausted", "damage", "temp", "buff", "stun", "immobile", "untargetable", "attached_to")} | {"might": g.might(cid), "move_blocked_by": sorted(c["move_blocked_by"])})
        players.append({"seat": p, "score": g.scores[p], "hand_count": len(g.hand(p)), "deck_count": len(g.deck[p]),
            "rune_deck_count": len(g.rune_deck[p]), "runes": g.runes[p], "pool": g.pools[p],
            "legend_exhausted": g.legends[p]["exhausted"], "cards": shown, "xp": g.xp[p],
            "known_rune_bottom": list(g._known_rune_bottom[p]),
            "known_main_top": [g.card(cid)["id"] for cid in g._known_top[p]] if p == viewer else [],
            "known_main_bottom": [[g.card(cid)["id"] for cid in group] for group in g._bottom_groups[p]] if p == viewer else []})
    fields = [{"id": ident if all(g.fields) or index == viewer else None, "controller": g.controller[index], "showdown": g.showdown == index}
              for index, ident in enumerate(g.fields)]
    decision = None
    if not g.over and g.to_move == viewer:
        decision = {"kind": g.decision["kind"], "summary": decision_summary(g),
                    "options": [{"action": a, "label": action_label(g, a)} for a, _, _ in g.decision["options"]]}
    return {"version": record.version, "human_seat": viewer, "to_move": g.to_move,
        "turn_player": g.current_turn_player, "turn": g.turn, "phase": g.phase, "mode": g.mode,
        "players": players, "fields": fields, "decision": decision, "over": g.over,
        "result": g.result() if g.over and not g.aborted else None, "aborted": g.aborted,
        "termination_reason": g.termination_reason, "log": record.log[-16:],
        "chain": [{"name": ABILITY_LABELS.get(item["name"], item["name"]), "controller": item["controller"], "targets": item["targets"]} for item in reversed(g.stack)],
        "last_search": record.last_search, "model": record.model_info}


def read_runs():
    result = []
    for file in sorted((ROOT / "runs").glob("*/summary.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            data["name"] = file.parent.name
            config_file = file.parent / "config.json"
            if config_file.exists():
                data["training_configuration"] = json.loads(config_file.read_text(encoding="utf-8"))["training"]
            data["progress"] = None
            timing_file = file.parent / "latest-timing.json"
            if timing_file.exists():
                data["latest_phase_timing"] = json.loads(timing_file.read_text(encoding="utf-8"))
            records = sorted((file.parent / "records").glob("iter_*.jsonl"))
            if records:
                lines = records[-1].read_text(encoding="utf-8").splitlines()
                if lines:
                    last = json.loads(lines[-1])
                    data["progress"] = {"iteration": int(records[-1].stem.split("_")[-1]), "games_recorded": len(lines),
                                        "last_status": last["status"], "last_decisions": last["decisions"]}
            farm_progress = file.parent / "farm" / "progress.json"
            if farm_progress.exists():
                live = json.loads(farm_progress.read_text(encoding="utf-8"))
                if data["progress"] is None or live["iteration"] >= data["progress"]["iteration"]:
                    data["progress"] = live
            from scripts.elo_ladder import read_ladder
            data["elo"] = read_ladder(file.parent)
            if "stability" in data.get("provenance",{}):
                from riftlab_stable.champion import read_champion
                data["champion"] = read_champion(file.parent)
            result.append(data)
        except (OSError, ValueError, KeyError):
            continue
    return result


class ResearchServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, run):
        super().__init__(address, Handler)
        self.models = ModelStore(run)
        self.games = {}
        self.games_lock = threading.Lock()
        self.compute = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        if args and str(args[1] if len(args) > 1 else "") != "200":
            super().log_message(format, *args)

    def _json(self, value, code=200):
        data = json.dumps(value, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self):
        host = self.headers.get("Host", "").split(":")[0].lower()
        origin = self.headers.get("Origin")
        if host not in {"127.0.0.1", "localhost"}:
            return False
        return origin is None or origin in {f"http://127.0.0.1:{self.server.server_port}", f"http://localhost:{self.server.server_port}"}

    def do_GET(self):
        if not self._host_ok():
            return self._json({"error": "Local requests only"}, 403)
        path = unquote(urlsplit(self.path).path)
        try:
            if path == "/api/capabilities":
                try:
                    _, model = self.server.models.get()
                except (ValueError, OSError) as error:
                    model = None
                return self._json({"engine": ENGINE_VERSION, "rules": RULES_VERSION, "backend": "zero-core-python-reference-puct",
                    "core_revision": CORE_PIN, "device": "cpu", "model": model,
                    "scope": "Experimental single-game mirror; supplied main deck; no learned sideboarding",
                    "limitations": ["Rules conformance is experimental", "Finite-budget sampled hidden worlds are not an equilibrium solution", "Playing strength is unproven"]})
            if path == "/api/runs":
                return self._json({"runs": read_runs()})
            if path.startswith("/api/games/"):
                gid = path.split("/")[3]
                record = self.server.games.get(gid)
                if not record:
                    return self._json({"error": "Game not found"}, 404)
                with record.lock:
                    if path.endswith("/export"):
                        if not record.game.over:
                            return self._json({"error": "Finish the game before exporting hidden deck data"}, 409)
                        return self._json({"format": "riftbound-zero-engine-replay", "version": 1, "seed": record.seed,
                            "config": record.game.config, "engine": ENGINE_VERSION, "actions": record.actions,
                            "provenance": record.model_provenance, "model": record.model_info})
                    return self._json(observation(record))
            if path.startswith("/api/"):
                return self._json({"error": "Unknown endpoint"}, 404)
            relative = "index.html" if path == "/" else path.lstrip("/")
            target = (ROOT / relative).resolve()
            allowed = target in {ROOT / "index.html", ROOT / "favicon.svg"} or any(target.is_relative_to(ROOT / d) for d in ("src", "docs"))
            if not allowed or not target.is_file():
                return self._json({"error": "Not found"}, 404)
            data = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", (mimetypes.guess_type(target.name)[0] or "application/octet-stream") + ("; charset=utf-8" if target.suffix in {".js", ".css", ".html", ".md"} else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)
        except Exception as error:
            self._json({"error": str(error)}, 400)

    def do_POST(self):
        if not self._host_ok():
            return self._json({"error": "Local requests only"}, 403)
        if self.headers.get_content_type() != "application/json":
            return self._json({"error": "JSON request required"}, 415)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                raise ValueError("Invalid request length")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("Expected a JSON object")
            path = urlsplit(self.path).path
            if path == "/api/games":
                human = body.get("seat", 0)
                if type(human) is not int or human not in (0, 1):
                    raise ValueError("Choose seat 0 or 1")
                seed = body.get("seed", secrets.randbelow(2**53))
                if type(seed) is not int or not 0 <= seed < 2**63:
                    raise ValueError("Seed must be a nonnegative integer below 2^63")
                with self.server.models.lock:
                    evaluator, model = self.server.models.get()
                    provenance = getattr(self.server.models, "provenance", None)
                record = GameRecord(Game(seed, {"record_trace": False, "max_turns": 200}), human, seed,
                                    model_info=model, evaluator=evaluator, model_provenance=provenance)
                gid = uuid.uuid4().hex
                with self.server.games_lock:
                    if len(self.server.games) >= 16:
                        self.server.games.pop(next(iter(self.server.games)))
                    self.server.games[gid] = record
                return self._json({"id": gid, **observation(record)}, 201)
            parts = path.split("/")
            if len(parts) != 5 or parts[:3] != ["", "api", "games"]:
                return self._json({"error": "Unknown endpoint"}, 404)
            record = self.server.games.get(parts[3])
            if not record:
                return self._json({"error": "Game not found"}, 404)
            with record.lock:
                if type(body.get("version")) is not int or body["version"] != record.version:
                    return self._json({"error": "Position changed; refresh the game"}, 409)
                g = record.game
                if g.over:
                    return self._json({"error": "Game is over"}, 409)
                if parts[4] == "action":
                    if g.to_move != record.human:
                        raise ValueError("It is the opponent's decision")
                    action = body.get("action")
                    if type(action) is not int or action not in g.legal():
                        raise ValueError("Illegal action for this position")
                    record.step(action)
                elif parts[4] in {"bot", "analyze"}:
                    if parts[4] == "bot" and g.to_move == record.human:
                        raise ValueError("It is your decision")
                    if parts[4] == "analyze" and g.to_move != record.human:
                        raise ValueError("Analyze your own decision only")
                    simulations = body.get("simulations", 8)
                    if type(simulations) is not int or not 1 <= simulations <= 64:
                        raise ValueError("Search budget must be 1 to 64 simulations")
                    with self.server.compute:
                        result = search(g, record.evaluator, simulations=simulations, seed=record.seed + record.version,
                                        deadline=time.monotonic() + 20, max_search_steps=1024)
                    analysis = {"model": record.model_info, "simulations": result.simulations, "seconds": result.elapsed_seconds,
                        "value": result.win[record.human], "options": [
                            {"action": action, "label": action_label(g, action), "visits": int(visits), "policy": float(pi)}
                            for action, visits, pi in zip(result.actions, result.visits, result.policy)]}
                    if parts[4] == "bot":
                        action = result.choose(np.random.default_rng(record.seed + record.version))
                        record.step(action)
                    else:
                        record.last_search = analysis
                else:
                    return self._json({"error": "Unknown endpoint"}, 404)
                return self._json(observation(record))
        except SearchDeadline:
            self._json({"error": "Search hit its time limit. Try a smaller simulation budget."}, 408)
        except (ValueError, KeyError, OSError, RuntimeError) as error:
            self._json({"error": str(error)}, 400)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5174)
    parser.add_argument("--run", type=Path, default=ROOT / "runs/irelia-farm-006")
    args = parser.parse_args()
    torch.set_num_threads(1)
    server = ResearchServer(("127.0.0.1", args.port), args.run)
    print(f"Rift Lab engine at http://127.0.0.1:{server.server_port}", flush=True)
    print("Research checkpoint; single-game mirror; playing strength unproven.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
