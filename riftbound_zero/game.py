"""Cloneable, experimental rules environment for the supplied Irelia mirror.

No UI counters or heuristic shortcuts are used as legal game actions. Choices,
payments, priority passes and combat assignments are explicit decisions. This
is a research implementation, not a tournament conformance certification.
"""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
from pathlib import Path
import random

import numpy as np

from .rules import enumerate_payments, score_event
from .combat import assignment_choices, combat_power

ROOT = Path(__file__).resolve().parents[1]
INPUT = json.loads((ROOT / "research/verified-card-effects.json").read_text(encoding="utf-8"))
SOURCE = json.loads((ROOT / "src/cards.json").read_text(encoding="utf-8"))
DEFINITIONS = {c["id"]: c for c in INPUT["cards"]}
NAMES = {c["name"]: c["id"] for c in INPUT["cards"]}
IDENTITIES = sorted(DEFINITIONS)
NUM_FEATURES, NUM_ACTIONS = 8192, 2048
ENGINE_VERSION = "irelia-reference-0.5"
RULES_VERSION = INPUT["coreRulesRevision"]
TRAINING_PROVENANCE = {
    "status": "experimental-faq-conformance-audited-engine",
    "rules_revision": RULES_VERSION,
    "verified_effects_sha256": hashlib.sha256((ROOT / "research/verified-card-effects.json").read_bytes()).hexdigest(),
    "match_format": "single-game; supplied main deck; sideboard cards implemented but no between-game swaps",
    "hidden_information": "Uniform current-hard-knowledge sampling constrained to Hidden identities; ambiguous hidden-capable hand knowledge may be forgotten; not a full-history belief or equilibrium solver",
    "ruling_priority": "Riftbound FAQ reviewed rulings, then official Core Rules and card text/errata, as requested by user",
    "faq_source_inventory_sha256": hashlib.sha256((ROOT / "research/audit/faq-source-index.json").read_bytes()).hexdigest(),
}

PASS, END, YES, SKIP = 0, 1, 2, 3
PLAY, FLOW, HIDDEN, HIDE, EQUIP, MOVE = 100, 160, 220, 280, 340, 400
EXHAUST_RUNE, RECYCLE_RUNE, CARD, LOCATION, CHAIN, PAYMENT, MISC = 460, 480, 600, 700, 720, 900, 1300
BOARD = {"base", "field0", "field1"}
LOCATIONS = ("base", "field0", "field1")


class RulesError(RuntimeError):
    pass


class Game:
    n_players, team_size, deferred, aborted = 2, 1, False, False

    def __init__(self, seed=1, config=None):
        self.config = dict(config or {})
        unknown = set(self.config) - {"first_player", "battlefields", "max_turns", "record_trace"}
        if unknown:
            raise ValueError(f"Unknown engine configuration: {sorted(unknown)}")
        self.rng = random.Random(seed)
        self.seed = seed
        self._search_viewer = None
        self.cards, self.deck, self.rune_deck, self.runes = {}, [[], []], [[], []], [[], []]
        self.pools = [{"energy": 0, "calm": 0, "chaos": 0} for _ in range(2)]
        self.scores, self.xp = [0, 0], [0, 0]
        self.legends = [{"exhausted": False}, {"exhausted": False}]
        self.scored = [set(), set()]
        self.controller = [None, None]
        self.staged = {}
        self.fields = [None, None]
        self.stack, self.pending, self.events = [], [], []
        self.decision = None
        self._serial, self._chain_origin = 0, None
        self._batch = 0
        self._chain_active, self._priority_passes = False, 0
        self._priority, self.focus, self._focus_passes = 0, 0, 0
        self.combat = None
        self.showdown = None
        self.mode, self.phase = "neutral", "setup"
        self.turn = 0
        self.current_turn_player = self.config.get("first_player", 0)
        if self.current_turn_player not in (0, 1):
            raise ValueError("first_player must be 0 or 1")
        self.first_player = self.current_turn_player
        self.turns_taken = [0, 0]
        self._start_stage = 0
        self._ending = False
        self._end_event_fired = False
        self._lethal_batch = None
        self._peak = [0, 0]
        self._winner = None
        self.termination_reason = None
        self._over = False
        self.trace = ()
        self._look_hidden_until = [-1, -1]
        self._known_bottom = [[], []]
        self._bottom_groups = [[], []]
        self._known_top = [[], []]
        self._known_rune_bottom = [[], []]
        self._mulligan_done = [False, False]
        for player in range(2):
            identities = [r["id"] for r in SOURCE["deck"]["main"] for _ in range(r["count"])]
            # Slot identity and draw order are independently randomized. An ID
            # never encodes a fixed card name or a card's hidden deck position.
            self.rng.shuffle(identities)
            champion = SOURCE["deck"]["champion"][0]["id"]
            for slot, ident in enumerate(identities + [champion]):
                cid = player * 40 + slot
                self.cards[cid] = self._new_card(cid, ident, player, "champion" if slot == 39 else "deck")
            self.deck[player] = list(range(player * 40, player * 40 + 39))
            self.rng.shuffle(self.deck[player])
            self.rune_deck[player] = ["calm"] * 6 + ["chaos"] * 6
            self.rng.shuffle(self.rune_deck[player])
            self.draw(player, 4)
        chosen = self.config.get("battlefields")
        if chosen is not None:
            if not isinstance(chosen, list) or len(chosen) != 2:
                raise ValueError("battlefields needs two supplied battlefield IDs or names")
            self.fields = [NAMES.get(n, n) for n in chosen]
            allowed = {x["id"] for x in SOURCE["deck"]["battlefields"]}
            if not set(self.fields) <= allowed:
                raise ValueError("Battlefield outside supplied list")
            self._ask_mulligan(self.first_player)
        else:
            self._ask_battlefield(0)

    @staticmethod
    def _new_card(cid, ident, owner, zone):
        return {"key": cid, "id": ident, "owner": owner, "zone": zone, "exhausted": False,
                "damage": 0, "temp": 0, "buff": False, "stun": False, "immobile": False, "move_blocked_by": set(),
                "untargetable": False, "attached_to": None, "incarnation": 0,
                "known_to": {owner} if zone == "champion" else set(), "hidden_turn": -1}

    @property
    def over(self):
        return self._over

    @property
    def to_move(self):
        return self.decision["player"] if self.decision else self.current_turn_player

    def result(self):
        if not self.over or self.aborted:
            raise RulesError("A nonterminal/aborted game has no outcome")
        return [1.0 if p == self._winner else 0.0 for p in range(2)]

    def margin(self, seat):
        return (self.scores[seat] - self.scores[1 - seat]) / 8

    def clone(self):
        return copy.deepcopy(self)

    def card(self, cid):
        return self.cards[cid]

    def defn(self, cid):
        return DEFINITIONS[self.cards[cid]["id"]]

    def name(self, cid):
        return self.defn(cid)["name"]

    def is_board(self, cid):
        return cid in self.cards and self.cards[cid]["zone"] in BOARD

    def units(self, player=None, location=None):
        return [k for k, c in self.cards.items() if c["zone"] in BOARD and "Unit" in self.defn(k)["type"]
                and (player is None or c["owner"] == player) and (location is None or c["zone"] == location)]

    def gear(self, player=None, location=None):
        return [k for k, c in self.cards.items() if c["zone"] in BOARD and self.defn(k)["type"] == "Gear"
                and (player is None or c["owner"] == player) and (location is None or c["zone"] == location)]

    def attachments(self, cid):
        return [k for k in self.gear() if self.cards[k]["attached_to"] == cid]

    def relative_id(self, cid, player):
        return cid % 40 + (0 if self.card(cid)["owner"] == player else 40)

    def might(self, cid):
        c, d = self.card(cid), self.defn(cid)
        value = (d.get("might") or 0) + c["temp"] + int(c["buff"])
        value += sum(self.defn(g).get("might") or 0 for g in self.attachments(cid))
        if self.name(cid) == "Orianna, Exquisite" and self.combat and c["zone"] == f"field{self.combat['field']}" and c["owner"] == self.combat["defender"]:
            value += 1
        return value

    def can_target(self, actor, cid):
        return self.is_board(cid) and not (self.card(cid)["owner"] != actor and self.card(cid)["untargetable"])

    def _log(self, text):
        if self.config.get("record_trace", True):
            self.trace += ({"turn": self.turn, "player": self.to_move, "text": text},)

    def prompt(self, player, kind, options, context=None):
        options = list(options)
        if not options:
            raise RulesError(f"Empty required decision: {kind}")
        if len({a for a, _, _ in options}) != len(options) or any(not 0 <= a < NUM_ACTIONS for a, _, _ in options):
            raise RulesError(f"Invalid/duplicate action vocabulary: {kind}")
        self.decision = {"player": player, "kind": kind, "options": options, "context": context or {}}

    def schedule(self, events):
        self.events[0:0] = events

    def legal(self):
        return [] if self.over else [x[0] for x in self.decision["options"]]

    def action_label(self, action):
        return next((label for a, label, _ in self.decision["options"] if a == action), f"illegal {action}")

    def step(self, action):
        if self.over or type(action) is not int or action not in self.legal():
            raise RulesError(f"Illegal action {action}")
        d = self.decision
        viewer = self._search_viewer if self._search_viewer is not None else d["player"]
        payload = next(v for a, _, v in d["options"] if a == action)
        self._log(self.action_label(action))
        self.decision = None
        self._choose(d["kind"], d["player"], payload, d["context"])
        self._advance()
        # zero-core requires revelations to split search children even if the
        # next legal IDs are identical. Hash ONLY the root observer's masked
        # information; never an opponent's private hand or sampled deck order.
        return [] if self.over else self.observation_key(viewer)

    def observation_key(self, viewer):
        digest = hashlib.blake2b(self.encode(viewer).tobytes(), digest_size=16).digest()
        return [int.from_bytes(digest[:8], "little"), int.from_bytes(digest[8:], "little")]

    def force_chance(self, keys):
        if keys:
            raise RulesError("Observation-hash revelations cannot be forced; use chance_k=0")

    def _ask_battlefield(self, player):
        self.prompt(player, "battlefield", [(40 + i, "Choose " + f["name"], f["id"])
                    for i, f in enumerate(SOURCE["deck"]["battlefields"])])

    def _ask_mulligan(self, player):
        hand = self.hand(player)
        self.prompt(player, "mulligan", [(16 + mask, "Keep all" if mask == 0 else "Replace " + ", ".join(self.name(hand[i]) for i in range(4) if mask >> i & 1),
                    [hand[i] for i in range(4) if mask >> i & 1]) for mask in range(16) if mask.bit_count() <= 2])

    def hand(self, player):
        return [k for k, c in self.cards.items() if c["owner"] == player and c["zone"] == "hand"]

    def _choose(self, kind, player, value, ctx):
        if kind == "battlefield":
            self.fields[player] = value
            self._ask_battlefield(1) if player == 0 else self._ask_mulligan(self.first_player)
        elif kind == "mulligan":
            for cid in value:
                self.card(cid)["zone"] = "aside"
            self.draw(player, len(value))
            self.rng.shuffle(value)  # CR417.5: simultaneous recycling randomizes bottom order
            for cid in value:
                self.card(cid)["zone"] = "deck"
            self.deck[player].extend(value)
            # The owner remembers the set put on the bottom, but does not
            # learn its randomized relative order (CR417.5).
            self._bottom_groups[player] = [tuple(sorted(value))] if value else []
            self._refresh_bottom_memory(player)
            self._mulligan_done[player] = True
            if player == self.first_player:
                self._ask_mulligan(1 - player)
            else:
                self._begin_turn(self.first_player)
        elif kind in {"window", "priority"}:
            self._window_action(player, value)
        elif kind == "cast_target":
            item = ctx["item"]
            if value is None:
                self._cast_after_targets(item)
            else:
                item["targets"].append(value)
                self._cast_targets(item)
        elif kind == "cast_location":
            ctx["item"]["data"]["destination"] = value
            self._cast_targets(ctx["item"])
        elif kind == "cast_chain":
            ctx["item"]["data"]["stack_target"] = value
            self._cast_after_targets(ctx["item"])
        elif kind == "hide_location":
            self._ask_payment(player, 0, {}, 1, [{"kind": "hide", "id": ctx["id"], "field": value}])
        elif kind == "show_off":
            item = ctx["item"]
            item["data"]["showoff"] = value is not None
            if value is not None:
                self.card(value)["known_to"].update((0, 1))
            self._cast_rune_targets(item)
        elif kind == "rune_target":
            item = ctx["item"]
            if value is None:
                item["data"]["rune_targets_done"] = True
            else:
                item["data"].setdefault("rune_targets", []).append(value)
            self._cast_rune_targets(item)
        elif kind == "payment":
            if "pool_after" in value:
                self.pools[player] = dict(value["pool_after"])
                self.schedule(ctx["then"])
            else:
                self._window_action(player, value)
                self._ask_payment(player, ctx["energy"], ctx["power"], ctx["rainbow"], ctx["then"])
        elif kind == "optional_cost":
            if value:
                self._ask_payment(player, ctx["energy"], ctx["power"], ctx["rainbow"], ctx["then"])
        elif kind == "move_destination":
            self._move_group_prompt(player, value, [ctx["first"]])
        elif kind == "move_group":
            if value is None:
                ids, dest = ctx["ids"], ctx["destination"]
                for cid in ids:
                    self.card(cid)["exhausted"] = True
                self.move(ids, dest, player)
            else:
                self._move_group_prompt(player, ctx["destination"], ctx["ids"] + [value])
        elif kind == "trigger_order":
            item = self.pending.pop(value)
            self._prepare_trigger(item)
        elif kind == "trigger_target":
            item = ctx["item"]
            if value is not None:
                item["targets"] = [value]
                tax = int(self.card(value)["owner"] != player and self.name(value) in {"Irelia, Fervent", "Vex, Apathetic"})
                self._ask_payment(player, 0, {}, tax, [{"kind": "finalize_item", "item": item}])
        elif kind == "legend_choose":
            if value:
                self.legends[player]["exhausted"] = True
                self._ask_payment(player, 0, {}, 1, [{"kind": "finalize_item", "item": ctx["item"]}])
        elif kind == "ready_runes":
            if value is not None:
                self.runes[player][value]["exhausted"] = False
                self._ready_runes_prompt(player, ctx["left"] - 1)
        elif kind == "rune_order":
            self.rune_deck[player].append(value)
            self._known_rune_bottom[player].append(value)
            remaining = list(ctx["domains"])
            remaining.remove(value)
            self._rune_order(player, remaining, ctx["then"])
        elif kind == "discard":
            self.return_card(value, "trash")
            self.schedule(ctx["then"])
        elif kind == "predict":
            if value and self.deck[player]:
                cid = self.deck[player].pop(0)
                self.deck[player].append(cid)
                self._forget_main_position(player, cid)
                self._bottom_groups[player].append((cid,))
                self._refresh_bottom_memory(player)
            self._known_top[player] = [] if value else self.deck[player][:1]
        elif kind == "guardian":
            self._apply_guardian(ctx["unit"], value)
        elif kind == "combat_target":
            combat = self.combat
            cid, amount = value["id"], value["amount"]
            combat["assigned"][player][cid] = combat["assigned"][player].get(cid, 0) + amount
            combat["remaining"][player] -= amount
            self._assign_combat(player)
        elif kind == "staged_order":
            self._open_showdown(value)
        else:
            from .effects import choose
            if not choose(self, kind, player, value, ctx):
                raise RulesError(f"Unknown decision handler: {kind}")

    def _begin_turn(self, player):
        self.current_turn_player = player
        self.turn += 1
        self.turns_taken[player] += 1
        self.scored = [set(), set()]
        self.phase, self._start_stage = "start", 0
        self._ending = False
        self._end_event_fired = False
        self._focus_passes = 0
        self._log(f"Seat {player + 1} starts turn {self.turn}")

    def _advance_start(self):
        p, stage = self.current_turn_player, self._start_stage
        self._start_stage += 1
        if stage == 0:
            for cid in list(self.units(p)) + list(self.gear(p)):
                self.ready(cid, p)
            for rune in self.runes[p]:
                rune["exhausted"] = False
            self.legends[p]["exhausted"] = False
        elif stage == 1:
            self._batch += 1
            for field in range(2):
                if self.controller[field] == p:
                    if not self._score(p, field, "hold"):
                        continue
                    for cid in self.gear(location=f"field{field}"):
                        if self.name(cid) == "The Good Stuff":
                            self.add_trigger("good_stuff_hold" if self.card(cid)["owner"] == p else "deploy_kill", self.card(cid)["owner"], cid)
        elif stage == 2:
            pass
        elif stage == 3:
            self.channel(p, 3 if p != self.first_player and self.turns_taken[p] == 1 else 2)
        elif stage == 4:
            self.draw(p, 1)
        else:
            self.pools = [{"energy": 0, "calm": 0, "chaos": 0} for _ in range(2)]
            self.phase = "main"

    def _advance(self):
        for _ in range(2000):
            if self.over or self.decision:
                return
            if self.events:
                self._event(self.events.pop(0))
                continue
            if self._cleanup():
                continue
            if self.over:
                return
            if self.combat and self.combat.get("stage") == "damage_done":
                self._combat_cleanup()
                continue
            if self.pending:
                # Simultaneous own triggers: choose finalization order. Different
                # controllers are processed in current-turn-player order.
                oldest = min(t["batch"] for t in self.pending)
                owner = next((p for p in (self.current_turn_player, 1 - self.current_turn_player)
                              if any(t["controller"] == p and t["batch"] == oldest for t in self.pending)))
                indexes = [i for i, t in enumerate(self.pending) if t["controller"] == owner and t["batch"] == oldest]
                if len(indexes) > 1:
                    self.prompt(owner, "trigger_order", [(MISC + j, "Finalize " + self.pending[i]["name"], i) for j, i in enumerate(indexes)])
                else:
                    self._prepare_trigger(self.pending.pop(indexes[0]))
                continue
            if self.stack:
                self._ask_window(self._priority, priority=True)
                return
            if self._chain_active:
                origin = self._chain_origin
                self._chain_active, self._chain_origin = False, None
                if self.mode == "showdown" and origin is not None:
                    self.focus = 1 - origin
                    self._focus_passes = 0
                # Only now is the turn Open. Repeat cleanup before offering a
                # discretionary action or beginning another staged showdown.
                continue
            if self.combat and self.combat.get("stage") == "result_pending":
                self._finish_combat()
                continue
            if self.combat and self.combat.get("stage") == "ending":
                self._end_combat()
                continue
            if self.phase == "start":
                self._advance_start()
                continue
            if self._ending and self.mode == "neutral" and not self.staged:
                self._finish_turn()
                continue
            if self.mode == "combat":
                self._assign_combat(self.combat["assigner"])
                continue
            if self.staged and self.mode == "neutral":
                fields = [f for f in self.staged if not (self.units(0, f"field{f}") and self.units(1, f"field{f}"))] or list(self.staged)
                if len(fields) > 1:
                    self.prompt(self.current_turn_player, "staged_order", [(LOCATION + i + 1, "Resolve " + self.field_name(i), i) for i in fields])
                else:
                    self._open_showdown(fields[0])
                continue
            self._ask_window(self.focus if self.mode == "showdown" else self.current_turn_player)
            return
        raise RulesError("Automatic rules loop did not reach a decision")

    def _event(self, event):
        k = event["kind"]
        p = event.get("player")
        if k == "finalize_item":
            self._finalize_item(event["item"])
        elif k == "decline_item":
            return
        elif k == "resolve_item":
            self._resolve_item(event["item"])
        elif k == "draw":
            self.draw(p, event.get("count", 1))
        elif k == "channel":
            self.channel(p, event.get("count", 1), event.get("exhausted", False))
        elif k == "move":
            self.move(event["ids"], event["destination"], event["actor"])
        elif k == "might":
            if self.is_board(event["id"]):
                self.card(event["id"])["temp"] += event["delta"]
        elif k == "ready":
            self.ready(event["id"], event["actor"])
        elif k == "kill":
            self.kill(event["id"], event.get("reason", "effect"))
        elif k == "attach":
            self.attach(event["gear"], event["unit"])
        elif k == "return":
            self.return_card(event["id"], event["zone"])
        elif k == "ready_legend":
            self.legends[p]["exhausted"] = False
        elif k == "stun":
            if self.is_board(event["id"]):
                self.card(event["id"])["stun"] = True
                if "blocked_player" in event:
                    self.card(event["id"])["move_blocked_by"].add(event["blocked_player"])
        elif k == "ready_chosen_runes":
            for choice in event["targets"]:
                if any(r is choice["rune"] for r in self.runes[choice["player"]]):
                    choice["rune"]["exhausted"] = False
        elif k == "predict":
            self.predict(p)
        elif k == "ready_runes":
            self._ready_runes_prompt(p, event.get("count", 2))
        elif k == "hide":
            c = self.card(event["id"])
            owner = c["owner"]
            # The selection from hand is private even if cards in that hand
            # were shown earlier. Forget exact associations, not public counts.
            hand = self.hand(owner)
            hidden_candidates = [k for k in hand if "[Hidden]" in self.defn(k)["effectiveText"]]
            inferred = len(hidden_candidates) == 1 and all(1 - owner in self.card(k)["known_to"] for k in hand)
            for hand_id in hidden_candidates:
                self.card(hand_id)["known_to"].discard(1 - owner)
            c["known_to"] = {owner}
            if inferred or self._look_hidden_until[1 - owner] == self.turn:
                c["known_to"].add(1 - owner)
            c.update(zone=f"hidden{event['field']}", hidden_turn=self.turn)
        elif k == "finish_spell":
            item = event["item"]
            if item["source"] is not None and self.card(item["source"])["zone"] == "chain":
                self.return_card(item["source"], "banish" if item.get("flow") else "trash")
            if item["kind"] == "spell":
                self._batch += 1
                for f in range(2):
                    if self.field_name(f) == "Abandoned Hall" and self.units(item["controller"], f"field{f}"):
                        self.add_trigger("hall", item["controller"], None, data={"field": f})
        else:
            from .effects import event_effect
            if not event_effect(self, event):
                raise RulesError(f"Unsupported scheduled effect {k}")

    def field_name(self, field):
        return DEFINITIONS[self.fields[field]]["name"]

    def _cleanup(self):
        if self._check_victory():
            return False
        lethal = [cid for cid in self.units() if self.card(cid)["damage"] > 0 and self.card(cid)["damage"] >= self.might(cid)]
        if lethal:
            if self._lethal_batch is None:
                self._batch += 1
                self._lethal_batch = self._batch
            self.kill(lethal[0], "lethal damage", trigger_batch=self._lethal_batch)
            return True
        self._lethal_batch = None
        changed = False
        for cid in self.gear():
            c = self.card(cid)
            if c["attached_to"] is None and c["zone"].startswith("field") and self.name(cid) != "The Good Stuff":
                c["zone"] = "base"
                changed = True
        if not self.stack and not self.pending and not self._chain_active:
            for field in range(2):
                if self.showdown == field:
                    continue
                p = self.controller[field]
                if p is not None and not self.units(p, f"field{field}"):
                    self.controller[field] = None
                    changed = True
        for field in range(2):
            if field in self.staged and self.showdown != field and not self.units(self.staged[field], f"field{field}"):
                del self.staged[field]
                for owner in (self.current_turn_player, 1 - self.current_turn_player):
                    if self.units(owner, f"field{field}") and self.controller[field] != owner:
                        self.staged[field] = owner
                        break
                changed = True
            for cid, c in self.cards.items():
                if c["zone"] == f"hidden{field}" and self.controller[field] != c["owner"]:
                    self.return_card(cid, "trash")
                    changed = True
        return changed

    def _check_victory(self):
        for p in range(2):
            if self.scores[p] >= 8 and self.scores[p] > self.scores[1 - p]:
                self._winner, self._over, self.termination_reason = p, True, "victory_score"
                self.decision = None
                return True
        return False

    def draw(self, player, count=1):
        burnouts = 0
        for _ in range(count):
            while not self.deck[player] and not self.over:
                trash = [k for k, c in self.cards.items() if c["owner"] == player and c["zone"] == "trash"]
                self.rng.shuffle(trash)
                for cid in trash:
                    self.card(cid)["zone"] = "deck"
                    self.card(cid)["known_to"] = set()
                self.deck[player].extend(trash)
                self._known_bottom[player] = []
                self._bottom_groups[player] = []
                self.scores[1 - player] += 1
                burnouts += 1
                # Only repeated Burn Out has an immediate-win exception.
                # Ordinary point gain waits for cleanup after the whole item.
                if burnouts > 1 and self._check_victory():
                    return
            if self.over:
                return
            cid = self.deck[player].pop(0)
            self.card(cid)["zone"] = "hand"
            self.card(cid)["known_to"].add(player)
            self._forget_main_position(player, cid)

    def channel(self, player, count=1, exhausted=False):
        for _ in range(min(count, len(self.rune_deck[player]))):
            if len(self.rune_deck[player]) == len(self._known_rune_bottom[player]):
                self._known_rune_bottom[player].pop(0)
            self.runes[player].append({"domain": self.rune_deck[player].pop(0), "exhausted": bool(exhausted)})

    def ready(self, cid, actor):
        if self.is_board(cid) and self.card(cid)["exhausted"]:
            self.card(cid)["exhausted"] = False
            if actor == self.card(cid)["owner"] and self.name(cid) == "Irelia, Fervent":
                self._batch += 1
                self.add_trigger("fervent", actor, cid, data={"incarnation": self.card(cid)["incarnation"]})

    def return_card(self, cid, zone):
        c = self.card(cid)
        if c["zone"] == "deck" and cid in self.deck[c["owner"]]:
            self.deck[c["owner"]].remove(cid)
        if c["zone"].startswith("hidden"):
            c["known_to"].update((0, 1))
        for gear in self.attachments(cid):
            self.card(gear)["attached_to"] = None
        c["attached_to"] = None
        c.update(zone=zone, exhausted=False, damage=0, temp=0, buff=False, stun=False,
                 immobile=False, move_blocked_by=set(), untargetable=False, incarnation=c["incarnation"] + 1)
        if zone in {"trash", "banish"}:
            c["known_to"].update((0, 1))
        elif zone == "hand":
            c["known_to"].add(c["owner"])
        elif zone == "deck":
            self.deck[c["owner"]].append(cid)

    def attach(self, gear, unit):
        if gear not in self.gear() or unit not in self.units() or self.card(gear)["owner"] != self.card(unit)["owner"]:
            return
        if self.card(gear)["attached_to"] == unit:
            return
        self.card(gear)["attached_to"] = unit
        self.card(gear)["zone"] = self.card(unit)["zone"]

    def kill(self, cid, reason="effect", trigger_batch=None):
        if not self.is_board(cid):
            return
        angels = [g for g in self.attachments(cid) if self.name(g) == "Guardian Angel"]
        if angels:
            if len(angels) > 1:
                p = self.card(cid)["owner"]
                self.prompt(p, "guardian", [(CARD + self.relative_id(g, p), "Replace death with " + self.name(g), g) for g in angels], {"unit": cid})
            else:
                self._apply_guardian(cid, angels[0])
            return
        p, name, loc = self.card(cid)["owner"], self.name(cid), self.card(cid)["zone"]
        if name == "Scuttle Crab":
            if trigger_batch is None:
                self._batch += 1
            self.add_trigger("scuttle_death", p, cid, data={"location": loc})
            if trigger_batch is not None:
                self.pending[-1]["batch"] = trigger_batch
        self.return_card(cid, "trash")

    def _apply_guardian(self, unit, gear):
        self.return_card(gear, "trash")
        c = self.card(unit)
        c["damage"], c["exhausted"] = 0, True
        self.recall(unit)

    def recall(self, cid):
        if self.is_board(cid):
            self.card(cid)["zone"] = "base"
            for gid in self.attachments(cid):
                self.card(gid)["zone"] = "base"

    def destinations(self, cid, standard=False, actor=None):
        c = self.card(cid)
        mover = c["owner"] if actor is None else actor
        if not self.is_board(cid) or ((standard or actor is not None) and
                (c["immobile"] or mover in c["move_blocked_by"])):
            return []
        result = [z for z in LOCATIONS if z != c["zone"]]
        if standard and c["zone"].startswith("field") and not any(self.name(g) == "Boots of Swiftness" for g in self.attachments(cid)):
            result = ["base"]
        return result

    def move(self, ids, destination, actor):
        changed = []
        for cid in ids:
            if destination not in self.destinations(cid, actor=actor):
                continue
            c = self.card(cid)
            c["zone"] = destination
            for gear in self.attachments(cid):
                self.card(gear)["zone"] = destination
            changed.append(cid)
        if destination.startswith("field"):
            f = int(destination[-1])
            for cid in changed:
                p = self.card(cid)["owner"]
                if self.controller[f] != p and self.showdown != f:
                    self.staged.setdefault(f, p)
        if self.showdown is not None and self.units(0, f"field{self.showdown}") and self.units(1, f"field{self.showdown}") and not self.combat:
            self.combat = {"field": self.showdown, "attacker": self._contest_player,
                           "defender": 1 - self._contest_player, "stage": "showdown"}

    def _score(self, player, field, source):
        result = score_event(self.scores[player], self.scored[player], source, f"field{field}",
                             battlefield_ids=("field0", "field1"))
        self.scores[player] = result["score"]
        self.scored[player] = set(result["scored_fields"])
        if result["draw"]:
            self.draw(player, result["draw"])
        if result["scored"] and source == "conquer":
            self._batch += 1
            self.add_trigger("legend_conquer", player, None)
            if self.field_name(field) == "Sunken Temple" and any(self.might(c) >= 5 for c in self.units(player, f"field{field}")):
                self.add_trigger("temple", player, None)
            if self.field_name(field) == "Targon's Peak":
                self.add_trigger("peak", player, None)
            for cid in self.units(player, f"field{field}"):
                if self.name(cid) == "Adaptatron":
                    self.add_trigger("adaptatron", player, cid)
        return result["scored"]

    def _open_showdown(self, field):
        self._contest_player = self.staged.pop(field)
        if not self.units(location=f"field{field}"):
            return
        self.showdown, self.mode, self.focus, self._focus_passes = field, "showdown", self._contest_player, 0
        if self.units(0, f"field{field}") and self.units(1, f"field{field}"):
            self.combat = {"field": field, "attacker": self._contest_player, "defender": 1 - self._contest_player, "stage": "showdown"}

    def _end_showdown(self):
        if self.combat and self.units(0, f"field{self.showdown}") and self.units(1, f"field{self.showdown}"):
            c, loc = self.combat, f"field{self.showdown}"
            c.update(stage="assign", remaining={}, assigned=[{}, {}], targets={})
            for p in (0, 1):
                c["remaining"][p] = combat_power([{"might": self.might(cid), "stunned": self.card(cid)["stun"],
                    "orianna": self.name(cid) == "Orianna, Exquisite", "friendly_gear_here": bool(self.gear(p, loc))} for cid in self.units(p, loc)])
                c["targets"][p] = [{"id": cid, "might": self.might(cid), "damage": self.card(cid)["damage"],
                    "backline": self.name(cid) == "Evelynn, Entrancing"} for cid in self.units(1 - p, loc)]
            self.mode, c["assigner"] = "combat", c["attacker"]
        else:
            self._establish_control()

    def _assign_combat(self, player):
        c = self.combat
        options = assignment_choices(c["targets"][player], c["remaining"][player], c["assigned"][player])
        if options:
            self.prompt(player, "combat_target", [(CARD + self.relative_id(o["id"], player), f"Assign {o['amount']} to {self.name(o['id'])}", o) for o in options])
            return
        if player == c["attacker"]:
            c["assigner"] = c["defender"]
            return
        for assignments in c["assigned"]:
            for cid, amount in assignments.items():
                self.card(cid)["damage"] += amount
        c["stage"] = "damage_done"
        self.mode = "showdown"

    def _combat_cleanup(self):
        c, loc = self.combat, f"field{self.combat['field']}"
        # Combat Special Cleanup: deaths/replacements were handled by
        # _cleanup, then heal and recall BEFORE any resulting FEPR.
        for cid in self.units():
            self.card(cid)["damage"] = 0
        if self.units(c["defender"], loc):
            for cid in self.units(c["attacker"], loc):
                self.recall(cid)
        c["stage"] = "result_pending"

    def _finish_combat(self):
        c, loc = self.combat, f"field{self.combat['field']}"
        if self.units(0, loc) and self.units(1, loc):
            field, attacker = c["field"], c["attacker"]
            self.combat, self.showdown, self.mode = None, None, "neutral"
            self.staged[field] = attacker
            return
        self._establish_control()

    def _end_combat(self):
        field, attacker = self.combat["field"], self.combat["attacker"]
        self.combat, self.showdown, self.mode = None, None, "neutral"
        for p in (attacker, 1 - attacker):
            if self.units(p, f"field{field}") and self.controller[field] != p:
                self.staged[field] = p
                break

    def _establish_control(self):
        field, loc = self.showdown, f"field{self.showdown}"
        present = [p for p in (0, 1) if self.units(p, loc)]
        previous = self.controller[field]
        if self.combat:
            # Attacker/defender designations persist through control and
            # conquer FEPR. Shield can make a defending conqueror Mighty.
            self.combat["stage"] = "ending"
        else:
            self.showdown, self.mode = None, "neutral"
        self.controller[field] = present[0] if len(present) == 1 else None
        if len(present) == 1 and previous != present[0]:
            self._score(present[0], field, "conquer")

    def _finish_turn(self):
        p = self.current_turn_player
        self._end_event_fired = True
        if any(self._peak):
            self._batch += 1
            for owner in (p, 1 - p):
                count, self._peak[owner] = self._peak[owner], 0
                for _ in range(count // 2):
                    self.add_trigger("peak_end", owner, None)
            return
        for cid in self.units():
            self.card(cid).update(damage=0, temp=0, stun=False, immobile=False, move_blocked_by=set(), untargetable=False)
        self.pools = [{"energy": 0, "calm": 0, "chaos": 0} for _ in range(2)]
        if self._cleanup() or self.pending or self.events or self.decision:
            return
        max_turns = self.config.get("max_turns", 200)
        if self.turn >= max_turns:
            self.aborted, self._over, self.termination_reason = True, True, "turn_limit"
            return
        self._begin_turn(1 - p)

    def _ready_runes_prompt(self, player, count):
        exhausted = [i for i, r in enumerate(self.runes[player]) if r["exhausted"]]
        if count > 0 and exhausted:
            self.prompt(player, "ready_runes", [(SKIP, "Stop readying runes", None)] +
                        [(MISC + i, "Ready " + self.runes[player][i]["domain"] + " rune", i) for i in exhausted], {"left": count})

    def _rune_order(self, player, domains, then):
        if len(set(domains)) > 1:
            self.prompt(player, "rune_order", [(MISC + i, "Recycle " + d + " next", d) for i, d in enumerate(sorted(set(domains)))], {"domains": domains, "then": then})
        else:
            self.rune_deck[player].extend(domains)
            self._known_rune_bottom[player].extend(domains)
            self.schedule(then)

    def reveal_hand(self, player, to):
        for cid in self.hand(player):
            self.card(cid)["known_to"].add(to)

    def reveal_hidden(self, player, to):
        self._look_hidden_until[to] = self.turn
        for c in self.cards.values():
            if c["owner"] == player and c["zone"].startswith("hidden"):
                c["known_to"].add(to)

    def add_xp(self, player, count):
        self.xp[player] += count

    def predict(self, player):
        if self.deck[player]:
            cid = self.deck[player][0]
            # Inspecting a formerly unordered bottom group refines the
            # observer's knowledge without duplicating the card in sampling.
            self._forget_main_position(player, cid)
            self._known_top[player] = [cid]
            self.prompt(player, "predict", [(SKIP, "Keep " + self.name(cid) + " on top", False), (YES, "Recycle " + self.name(cid), True)])

    def _refresh_bottom_memory(self, player):
        self._known_bottom[player] = [cid for group in self._bottom_groups[player] for cid in group]

    def _forget_main_position(self, player, cid):
        self._bottom_groups[player] = [tuple(k for k in group if k != cid) for group in self._bottom_groups[player]]
        self._bottom_groups[player] = [group for group in self._bottom_groups[player] if group]
        self._refresh_bottom_memory(player)
        self._known_top[player] = [k for k in self._known_top[player] if k != cid]

    def _payment_plans(self, player, energy=0, power=None, rainbow=0, *, runes=None, pool=None):
        power = power or {}
        pool = self.pools[player] if pool is None else pool
        runes = self.runes[player] if runes is None else runes
        base = {d: min(pool[d], power.get(d, 0)) for d in ("calm", "chaos")}
        need = {d: max(0, power.get(d, 0) - pool[d]) for d in ("calm", "chaos")}
        plans, seen = [], set()
        for calm in range(min(rainbow, pool["calm"] - base["calm"]) + 1):
            for chaos in range(min(rainbow - calm, pool["chaos"] - base["chaos"]) + 1):
                for plan in enumerate_payments(runes, max(0, energy - pool["energy"]), need, rainbow - calm - chaos):
                    after = {"energy": max(0, pool["energy"] - energy), "calm": pool["calm"] - base["calm"] - calm, "chaos": pool["chaos"] - base["chaos"] - chaos}
                    signature = (tuple(plan["exhaust"]), tuple(plan["recycle"]), tuple(after.values()))
                    if signature not in seen:
                        seen.add(signature)
                        plans.append({**plan, "pool_after": after})
        return plans

    def _ask_payment(self, player, energy, power, rainbow, then):
        plans = self._payment_plans(player, energy, power, rainbow)
        if not plans:
            raise RulesError("A finalized choice has no legal cost payment")
        # Add abilities may be used during payment (CR430.3). Keep physical
        # choices: another chain item may already target a particular rune.
        payable = [plan for plan in plans if not plan["exhaust"] and not plan["recycle"]]
        if len(payable) == 1:
            self.pools[player] = dict(payable[0]["pool_after"])
            self.schedule(then)
            return
        options = [(PAYMENT + i, self._payment_label(player, plan), plan) for i, plan in enumerate(payable)]
        if not payable:
            for index, rune in enumerate(self.runes[player]):
                if not rune["exhausted"]:
                    board = [dict(r) for r in self.runes[player]]
                    board[index]["exhausted"] = True
                    pool = {**self.pools[player], "energy": self.pools[player]["energy"] + 1}
                    if self._payment_plans(player, energy, power, rainbow, runes=board, pool=pool):
                        options.append((EXHAUST_RUNE + index, f"Exhaust {rune['domain'].title()} rune {index + 1}: add 1 Energy", {"type": "rune_energy", "index": index}))
                board = self.runes[player][:index] + self.runes[player][index + 1:]
                pool = {**self.pools[player], rune["domain"]: self.pools[player][rune["domain"]] + 1}
                if self._payment_plans(player, energy, power, rainbow, runes=board, pool=pool):
                    options.append((RECYCLE_RUNE + index, f"Recycle {rune['domain'].title()} rune {index + 1}: add 1 Power", {"type": "rune_power", "index": index}))
        if not options:
            raise RulesError("Payment has no completion-preserving resource choice")
        self.prompt(player, "payment", options, {"then": then, "energy": energy, "power": power, "rainbow": rainbow})

    def _payment_label(self, player, plan):
        e = [self.runes[player][i]["domain"] for i in plan["exhaust"]]
        r = [self.runes[player][i]["domain"] for i in plan["recycle"]]
        return f"Pay: exhaust {e}; recycle {r}; floating {plan['pool_after']}"

    def _execute_payment(self, player, plan):
        board = self.runes[player]
        for i in plan["exhaust"]:
            if board[i]["exhausted"]:
                raise RulesError("Cannot exhaust an exhausted rune")
            board[i]["exhausted"] = True
        domains = [board[i]["domain"] for i in plan["recycle"]]
        self.runes[player] = [r for i, r in enumerate(board) if i not in plan["recycle"]]
        self.pools[player] = dict(plan["pool_after"])
        return domains

    def pay_optional(self, player, energy=0, power=None, rainbow=0, then_events=None):
        if self._payment_plans(player, energy, power, rainbow):
            self.prompt(player, "optional_cost", [(SKIP, "Decline optional cost", False), (YES, "Pay optional cost", True)], {"energy": energy, "power": power or {}, "rainbow": rainbow, "then": then_events or []})

    def _cost(self, item):
        if item["name"] == "equip":
            return 0, {self.defn(item["source"])["domains"][0].lower(): 1}, 0
        if item["kind"] == "ability":
            energy = 1 if item["name"] in {"legend_conquer", "temple"} else 0
            power, rainbow = {}, int(item["name"] == "legend_ready")
        else:
            d = self.defn(item["source"])
            energy, power, rainbow = d.get("energy") or 0, {}, 0
            if item.get("flow"):
                energy = 2
            elif item["data"].get("hidden"):
                energy = 0
            else:
                count = d.get("power") or 0
                if len(d["domains"]) == 1 and d["domains"][0].lower() in ("calm", "chaos"):
                    power[d["domains"][0].lower()] = count
                else:
                    rainbow = count
                if d["name"] == "Find Your Center" and self.scores[1 - item["controller"]] >= 5:
                    energy = max(0, energy - 2)
        for cid in item["targets"]:
            if self.card(cid)["owner"] != item["controller"] and self.name(cid) in {"Irelia, Fervent", "Vex, Apathetic"}:
                rainbow += 1
        return energy, power, rainbow

    def _item(self, name, controller, source=None, targets=None, data=None, kind="ability", flow=False):
        self._serial += 1
        d = self.defn(source) if source is not None else {}
        energy, power = d.get("energy") or 0, d.get("power") or 0
        if kind == "ability":
            energy = 1 if name in {"legend_conquer", "temple"} else 0
            power = 1 if name in {"equip", "legend_ready"} else 0
        return {"serial": self._serial, "kind": kind, "name": name, "controller": controller, "source": source, "targets": list(targets or []), "data": dict(data or {}), "flow": flow, "base_energy": energy, "base_power": power}

    def _timing(self, cid, player, priority=False, hidden=False):
        if not priority and self.mode == "neutral" and self.phase == "main" and player == self.current_turn_player:
            return True
        text = self.defn(cid)["effectiveText"]
        if priority:
            return hidden or "[Reaction]" in text
        return self.mode == "showdown" and (hidden or "[Reaction]" in text or "[Action]" in text)

    def _card_targets(self, item):
        p, name, n = item["controller"], item["name"], len(item["targets"])
        own, enemy, all_units = set(self.units(p)), set(self.units(1 - p)), set(self.units())
        if name == "equip":
            pool = own - {self.card(item["source"])["attached_to"]}
        elif name in {"Battle Preparations", "Discipline", "Defiant Dance"}:
            pool = all_units
        elif name == "Charm":
            pool = {cid for cid in enemy if self.destinations(cid)}
        elif name in {"Hunker Down", "Twilight Shroud"}:
            pool = own
        elif name == "Ride the Wind":
            pool = {cid for cid in own if self.destinations(cid)}
        elif name == "Flash":
            pool = own
        elif name == "Star-Crossed":
            pool = own if n == 0 else enemy
        else:
            return []
        return [cid for cid in sorted(pool) if cid not in item["targets"] and self.can_target(p, cid)]

    def _counter_targets(self, item):
        name, p = item["name"], item["controller"]
        result = []
        for target in self.stack:
            if name == "Defy" and target["kind"] == "spell" and target["base_energy"] <= 4 and target["base_power"] <= 1:
                result.append(target)
            elif name == "Abandon" and target["kind"] == "spell":
                result.append(target)
            elif name == "Not So Fast" and target["controller"] != p and any(self.is_board(cid) and self.card(cid)["owner"] == p for cid in target["targets"]):
                result.append(target)
        return result

    def _can_start(self, cid, player, flow=False, hidden=False):
        name, d = self.name(cid), self.defn(cid)
        temp = {"source": cid, "name": name, "controller": player, "targets": [], "kind": "spell" if "Spell" in d["type"] else "permanent", "data": {"hidden": hidden}, "flow": flow}
        if not self._payment_plans(player, *self._cost(temp)):
            return False
        if name in {"Defy", "Abandon", "Not So Fast"}:
            return bool(self._counter_targets(temp))
        required = 2 if name in {"Defiant Dance", "Star-Crossed"} else 0 if name == "Flash" else 1
        if name in {"Battle Preparations", "Discipline", "Defiant Dance", "Charm", "Hunker Down", "Twilight Shroud", "Ride the Wind", "Star-Crossed"}:
            for first in self._card_targets(temp):
                temp["targets"] = [first]
                if not self._payment_plans(player, *self._cost(temp)):
                    temp["targets"] = []
                    continue
                if required < 2:
                    return True
                for second in self._card_targets(temp):
                    temp["targets"] = [first, second]
                    if self._payment_plans(player, *self._cost(temp)):
                        return True
                    temp["targets"] = [first]
                temp["targets"] = []
            return False
        return True

    def _ask_window(self, player, priority=False):
        options = [(PASS, "Pass priority" if priority else "Pass focus", {"type": "pass"})] if priority or self.mode == "showdown" else [(END, "End turn", {"type": "end"})]
        for cid, c in self.cards.items():
            if c["owner"] != player:
                continue
            slot = cid % 40
            hidden = c["zone"].startswith("hidden") and c["hidden_turn"] < self.turn
            flow = c["zone"] == "trash" and self.name(cid) == "Twilight Shroud"
            if (c["zone"] in {"hand", "champion"} or hidden or flow) and self._timing(cid, player, priority, hidden) and self._can_start(cid, player, flow, hidden):
                options.append(((HIDDEN if hidden else FLOW if flow else PLAY) + slot, "Play " + self.name(cid) + (" from hidden" if hidden else " with Flow" if flow else ""), {"type": "play", "id": cid, "hidden": hidden, "flow": flow}))
            if not priority and player == self.current_turn_player and c["zone"] in {"hand", "champion"} and "[Hidden]" in self.defn(cid)["effectiveText"] and self._payment_plans(player, 0, {}, 1):
                fields = [f for f in range(2) if self.controller[f] == player and not any(o["zone"] == f"hidden{f}" for o in self.cards.values())]
                if fields:
                    options.append((HIDE + slot, "Hide " + self.name(cid), {"type": "hide", "id": cid, "fields": fields}))
            if not priority and self.mode == "neutral" and player == self.current_turn_player and self.is_board(cid):
                if self.defn(cid).get("equipment") and c["attached_to"] is None:
                    equip = {"source": cid, "name": "equip", "controller": player, "targets": [], "kind": "ability", "data": {}}
                    if self._card_targets(equip) and self._payment_plans(player, *self._cost(equip)):
                        options.append((EQUIP + slot, "Equip " + self.name(cid), {"type": "equip", "id": cid}))
                if cid in self.units(player) and not c["exhausted"] and self.destinations(cid, True):
                    options.append((MOVE + slot, "Move " + self.name(cid), {"type": "move", "id": cid}))
        for domain in ("calm", "chaos"):
            for index, rune in enumerate(self.runes[player]):
                if rune["domain"] == domain:
                    if not rune["exhausted"]:
                        options.append((EXHAUST_RUNE + index, f"Float Energy from {domain} rune {index + 1}", {"type": "rune_energy", "index": index}))
                    options.append((RECYCLE_RUNE + index, f"Float Power from {domain} rune {index + 1}", {"type": "rune_power", "index": index}))
        self.prompt(player, "priority" if priority else "window", options)

    def _window_action(self, player, value):
        t = value["type"]
        if t == "end":
            self._ending = True
        elif t == "pass":
            if self.stack:
                self._priority_passes += 1
                if self._priority_passes == 2:
                    item = self.stack.pop()
                    self._priority_passes = 0
                    self._resolve_item(item)
                    if self.stack:
                        self._priority = self.stack[-1]["controller"]
                else:
                    self._priority = 1 - player
            else:
                self._focus_passes += 1
                if self._focus_passes == 2:
                    self._end_showdown()
                else:
                    self.focus = 1 - player
        elif t == "rune_energy":
            self.runes[player][value["index"]]["exhausted"] = True
            self.pools[player]["energy"] += 1
            self._priority = player
            self._priority_passes = self._focus_passes = 0
        elif t == "rune_power":
            rune = self.runes[player].pop(value["index"])
            self.pools[player][rune["domain"]] += 1
            self.rune_deck[player].append(rune["domain"])
            self._known_rune_bottom[player].append(rune["domain"])
            self._priority = player
            self._priority_passes = self._focus_passes = 0
        elif t == "move":
            cid = value["id"]
            self.prompt(player, "move_destination", [(LOCATION + LOCATIONS.index(loc), "Move to " + loc, loc) for loc in self.destinations(cid, True)], {"first": cid})
        elif t == "hide":
            self.prompt(player, "hide_location", [(LOCATION + f + 1, "Hide at " + self.field_name(f), f) for f in value["fields"]], {"id": value["id"]})
        else:
            cid = value["id"]
            kind = "ability" if t == "equip" else "spell" if "Spell" in self.defn(cid)["type"] else "permanent"
            item = self._item("equip" if t == "equip" else self.name(cid), player, cid, kind=kind, data={"hidden": value.get("hidden", False), "hidden_field": int(self.card(cid)["zone"][-1]) if value.get("hidden") else None}, flow=value.get("flow", False))
            self._cast_targets(item)

    def _move_group_prompt(self, player, destination, ids):
        candidates = [cid for cid in self.units(player) if cid not in ids and not self.card(cid)["exhausted"] and destination in self.destinations(cid, True)]
        self.prompt(player, "move_group", [(YES, "Move selected group", None)] + [(CARD + self.relative_id(cid, player), "Include " + self.name(cid), cid) for cid in candidates], {"ids": ids, "destination": destination})

    def _cast_targets(self, item):
        p, name, d = item["controller"], item["name"], self.defn(item["source"])
        if item["kind"] == "permanent" and "destination" not in item["data"]:
            if item["data"].get("hidden"):
                locations = [f"field{item['data']['hidden_field']}"]
            elif name == "The Good Stuff":
                locations = ["field0", "field1"]
            elif "Unit" in d["type"]:
                locations = ["base"] + [f"field{f}" for f in range(2) if self.controller[f] == p]
            else:
                locations = ["base"]
            self.prompt(p, "cast_location", [(LOCATION + LOCATIONS.index(loc), "Play to " + loc, loc) for loc in locations], {"item": item})
            return
        if name in {"Defy", "Abandon", "Not So Fast"} and "stack_target" not in item["data"]:
            self.prompt(p, "cast_chain", [(CHAIN + i, "Counter " + target["name"], target["serial"]) for i, target in enumerate(self._counter_targets(item))], {"item": item})
            return
        count = 2 if name in {"Defiant Dance", "Star-Crossed", "Flash"} else 1 if name in {"equip", "Battle Preparations", "Discipline", "Charm", "Hunker Down", "Twilight Shroud", "Ride the Wind"} else 0
        if len(item["targets"]) < count:
            candidates = []
            for cid in self._card_targets(item):
                probe = {**item, "targets": item["targets"] + [cid]}
                if self._payment_plans(p, *self._cost(probe)):
                    if name in {"Defiant Dance", "Star-Crossed"} and not item["targets"] and not any(self._payment_plans(p, *self._cost({**probe, "targets": probe["targets"] + [other]})) for other in self._card_targets(probe)):
                        continue
                    candidates.append(cid)
            options = [(CARD + self.relative_id(cid, p), "Choose " + self.name(cid), cid) for cid in candidates]
            if name == "Flash":
                options.insert(0, (YES, "Finish choosing Flash targets", None))
            self.prompt(p, "cast_target", options, {"item": item})
            return
        self._cast_after_targets(item)

    def _cast_after_targets(self, item):
        p, name = item["controller"], item["name"]
        if name in {"Charm", "Ride the Wind"} and "destination" not in item["data"]:
            self.prompt(p, "cast_location", [(LOCATION + LOCATIONS.index(loc), "Choose destination " + loc, loc) for loc in self.destinations(item["targets"][0])], {"item": item})
            return
        if name == "Battle Preparations" and "showoff" not in item["data"]:
            choices = [cid for cid, c in self.cards.items() if c["owner"] == p and c["zone"] in BOARD | {"hand"} and self.defn(cid)["type"] == "Gear"]
            self.prompt(p, "show_off", [(SKIP, "Do not Show Off", None)] + [(CARD + self.relative_id(cid, p), "Show Off " + self.name(cid), cid) for cid in choices], {"item": item})
            return
        self._cast_rune_targets(item)

    def _cast_rune_targets(self, item):
        data = item["data"]
        required = item["name"] == "peak_end" or (item["name"] == "Battle Preparations" and data.get("showoff"))
        selected = data.get("rune_targets", [])
        if required and not data.get("rune_targets_done") and len(selected) < 2:
            p = item["controller"]
            options = [(YES, "Finish choosing runes", None)]
            for owner in (p, 1 - p):
                for i, rune in enumerate(self.runes[owner]):
                    if not any(v["rune"] is rune for v in selected):
                        label = f"Choose {'your' if owner == p else 'enemy'} {rune['domain'].title()} rune {i + 1}"
                        options.append((1500 + (0 if owner == p else 12) + i, label, {"player": owner, "rune": rune}))
            self.prompt(p, "rune_target", options, {"item": item})
        elif item["kind"] in {"spell", "permanent"} or item["name"] == "equip":
            self._pay_item(item)
        else:
            self._finalize_item(item)

    def _pay_item(self, item):
        self._ask_payment(item["controller"], *self._cost(item), [{"kind": "finalize_item", "item": item}])

    def add_trigger(self, name, controller, source, targets=None, data=None):
        item = self._item(name, controller, source, targets, data)
        item["batch"] = self._batch
        self.pending.append(item)

    def _prepare_trigger(self, item):
        name, p = item["name"], item["controller"]
        if name == "legend_ready":
            if not self.legends[p]["exhausted"] and self._payment_plans(p, 0, {}, 1):
                self.prompt(p, "legend_choose", [(SKIP, "Decline Blade Dancer", False), (YES, "Exhaust legend and pay Power to ready chosen unit", True)], {"item": item})
        elif name in {"legend_conquer", "temple"}:
            self.pay_optional(p, energy=1, then_events=[{"kind": "finalize_item", "item": item}])
        elif name in {"hall", "tideturner", "evelynn_hidden", "edge_hidden", "adaptatron"}:
            from .effects import prepare_trigger
            prepare_trigger(self, item)
        elif name == "peak_end":
            self._cast_rune_targets(item)
        else:
            self._finalize_item(item)

    def _finalize_item(self, item):
        p = item["controller"]
        item["refs"] = {cid: self.card(cid)["incarnation"] for cid in item["targets"]}
        self._chain_active = True
        # Even immediately resolving permanents were added to the chain and
        # break consecutive passes (CR337.2, 339). Re-offer priority for the
        # newest remaining item after they resolve (CR337.4, 340.4).
        self._priority_passes = 0
        if item["kind"] in {"spell", "permanent"}:
            self._chain_origin = p if self._chain_origin is None and not self.stack else self._chain_origin
            self.card(item["source"])["zone"] = "chain"
            self.card(item["source"])["known_to"].update((0, 1))
        if item["kind"] == "permanent":
            self._resolve_item(item)
            self._priority = self.stack[-1]["controller"] if self.stack else p
        else:
            self.stack.append(item)
            self._priority, self._priority_passes = p, 0
        for cid in item["targets"]:
            if cid in self.units(p):
                self._batch += 1
                if self.name(cid) == "Irelia, Fervent":
                    self.add_trigger("fervent", p, cid, data={"incarnation": self.card(cid)["incarnation"]})
                self.add_trigger("legend_ready", p, None, data={"unit": cid, "incarnation": self.card(cid)["incarnation"]})

    def _resolve_item(self, item):
        if item["kind"] == "permanent":
            cid, p = item["source"], item["controller"]
            c = self.card(cid)
            c["zone"] = item["data"]["destination"]
            c["exhausted"] = "Unit" in self.defn(cid)["type"]
            c["incarnation"] += 1
            self._log("Resolved " + self.name(cid))
            self._batch += 1
            if "Unit" in self.defn(cid)["type"]:
                for vex in self.units(1 - p):
                    if self.name(vex) == "Vex, Apathetic" and self.card(vex)["zone"].startswith("field"):
                        self.add_trigger("vex_play", 1 - p, vex, data={"unit": cid, "incarnation": c["incarnation"], "player": p})
            trigger = {"Scuttle Crab": "scuttle_play", "Tideturner": "tideturner", "The Good Stuff": "good_stuff_play"}.get(self.name(cid))
            if trigger:
                self.add_trigger(trigger, p, cid)
            if item["data"].get("hidden"):
                if self.name(cid) == "Edge of Night":
                    self.add_trigger("edge_hidden", p, cid, data={"field": item["data"]["hidden_field"]})
                if self.name(cid) == "Evelynn, Entrancing" and p == self.current_turn_player:
                    self.add_trigger("evelynn_hidden", p, cid)
        else:
            from .effects import resolve
            self.schedule([{ "kind": "finish_spell", "item": item}])
            resolve(self, item)

    def valid_targets(self, item):
        return [cid for cid in item["targets"] if self.can_target(item["controller"], cid) and self.card(cid)["incarnation"] == item.get("refs", {}).get(cid, self.card(cid)["incarnation"])]

    def counter(self, serial, to_hand=False):
        target = next((t for t in self.stack if t["serial"] == serial), None)
        if target is None:
            return
        self.stack.remove(target)
        if target["kind"] == "spell" and target["source"] is not None:
            self.return_card(target["source"], "banish" if target.get("flow") else "hand" if to_hand else "trash")
        if self.stack:
            self._priority = self.stack[-1]["controller"]

    def determinize(self, viewer, seed):
        """Sample root-unseen identities and order, retaining learned cards."""
        rng = random.Random(seed)
        self._search_viewer = viewer
        if self.phase == "setup" and viewer == 1 and self.fields[1] is None and self.fields[0] is not None:
            self.fields[0] = rng.choice(SOURCE["deck"]["battlefields"])["id"]
        for p in (0, 1):
            fixed_positions = set(self._known_top[p] + self._known_bottom[p])
            fixed_identity = fixed_positions if p == viewer else set()
            unknown = [cid for cid, c in self.cards.items() if c["owner"] == p and cid not in fixed_identity and (c["zone"] == "deck" or (p != viewer and (c["zone"] == "hand" or c["zone"].startswith("hidden")) and viewer not in c["known_to"] and not (c["zone"].startswith("hidden") and self._look_hidden_until[viewer] == self.turn)))]
            identities = [self.card(cid)["id"] for cid in unknown]
            hidden = [cid for cid in unknown if self.card(cid)["zone"].startswith("hidden")]
            # Face-down placement is public evidence of Hidden in this pool.
            # Uniform sampling without this constraint invents illegal worlds.
            eligible = [ident for ident in identities if "[Hidden]" in DEFINITIONS[ident]["effectiveText"]]
            rng.shuffle(eligible)
            if len(eligible) < len(hidden):
                raise RulesError("No observation-consistent Hidden assignment")
            for cid, ident in zip(hidden, eligible):
                self.card(cid)["id"] = ident
                identities.remove(ident)
            rng.shuffle(identities)
            for cid, ident in zip([cid for cid in unknown if cid not in hidden], identities):
                self.card(cid)["id"] = ident
            prefix = [cid for cid in self.deck[p] if cid not in fixed_positions]
            rng.shuffle(prefix)
            bottom = []
            for group in self._bottom_groups[p]:
                order = list(group)
                rng.shuffle(order)
                bottom.extend(order)
            self.deck[p] = list(self._known_top[p]) + prefix + bottom
            # Recycled rune order is public, including the owner's ordering
            # choice for simultaneous recycling. Only the unknown prefix is sampled.
            suffix = self._known_rune_bottom[p]
            cutoff = len(self.rune_deck[p]) - len(suffix)
            unknown_runes = self.rune_deck[p][:cutoff]
            rng.shuffle(unknown_runes)
            self.rune_deck[p] = unknown_runes + list(suffix)
        self.rng = rng

    def encode(self, viewer):
        from .features import encode
        return encode(self, viewer)
