"""Versioned, seat-relative policy observation; private data stays masked."""
import numpy as np

NUM_FEATURES = 8192
FEATURE_VERSION = 4


def encode(game, viewer):
    from .game import BOARD, DEFINITIONS, IDENTITIES, NAMES
    if viewer not in (0, 1):
        raise ValueError("viewer must be 0 or 1")
    row = np.zeros(NUM_FEATURES, dtype=np.float32)
    zones = ("deck", "hand", "champion", "base", "field0", "field1", "trash", "banish", "chain", "hidden0", "hidden1", "aside")
    for cid, c in game.cards.items():
        v = row[game.relative_id(cid, viewer) * 64:][:64]
        visible = c["zone"] in BOARD | {"champion", "trash", "banish", "chain"} or (c["zone"] == "hand" and viewer in c["known_to"]) or (c["zone"].startswith("hidden") and (c["owner"] == viewer or viewer in c["known_to"] or game._look_hidden_until[viewer] == game.turn))
        known_top, known_bottom = game._known_top[viewer], game._known_bottom[viewer]
        known_position = c["owner"] == viewer and c["zone"] == "deck" and cid in known_top + known_bottom
        visible |= known_position
        # Unknown physical-card slots are not public information. Exposing their
        # zone would identify an unseen draw/hide from a previously seen slot.
        if not visible:
            continue
        if visible:
            v[IDENTITIES.index(c["id"])] = 1
        v[30 + zones.index(c["zone"])] = 1
        if c["zone"].startswith("hidden"):
            v[51] = min(1, max(0, game.turn - c["hidden_turn"]) / 20)
        if visible:
            v[42:51] = [float(c["exhausted"]), c["damage"] / 12, c["temp"] / 12, float(c["buff"]), float(c["stun"]), float(c["immobile"]), float(c["untargetable"]), (game.relative_id(c["attached_to"], viewer) + 1) / 80 if c["attached_to"] is not None else 0, float(viewer in c["known_to"])]
            if known_position:
                if cid in known_top:
                    v[52] = (known_top.index(cid) + 1) / 40
                if cid in known_bottom:
                    v[53] = next(index + 1 for index, group in enumerate(game._bottom_groups[viewer]) if cid in group) / 40
            v[54:60] = [float(game.name(cid) in {"Irelia, Fervent", "Vex, Apathetic"}), (game.defn(cid).get("might") or 0) / 12,
                          float("Unit" in game.defn(cid)["type"]), game.might(cid) / 12,
                          float(game.name(cid) == "Twilight Shroud" and c["zone"] == "trash"), float(c["zone"] in BOARD)]
            v[60:62] = [float(viewer in c["move_blocked_by"]), float(1 - viewer in c["move_blocked_by"])]
    g = row[5120:]
    for j, p in enumerate((viewer, 1 - viewer)):
        start = j * 32
        g[start:start + 15] = [game.scores[p] / 8, len(game.deck[p]) / 39, len(game.hand(p)) / 40, len(game.rune_deck[p]) / 12,
            game.pools[p]["energy"] / 12, game.pools[p]["calm"] / 12, game.pools[p]["chaos"] / 12, float(game.legends[p]["exhausted"]), game.xp[p] / 20,
            sum(r["domain"] == "calm" and not r["exhausted"] for r in game.runes[p]) / 6,
            sum(r["domain"] == "chaos" and not r["exhausted"] for r in game.runes[p]) / 6,
            sum(r["domain"] == "calm" and r["exhausted"] for r in game.runes[p]) / 6,
            sum(r["domain"] == "chaos" and r["exhausted"] for r in game.runes[p]) / 6,
            float("field0" in game.scored[p]), float("field1" in game.scored[p])]
    g[64:76] = [game.turn / 100, float(game.current_turn_player == viewer), float(game.to_move == viewer), float(game.mode == "showdown"),
        float(bool(game.stack)), len(game.stack) / 80, game._priority_passes / 2, game._focus_passes / 2,
        float(game.phase == "start"), float(game._ending), float(game.focus == viewer), float(game._priority == viewer)]
    g[76:80] = [float(game._end_event_fired), game._peak[viewer] / 4, game._peak[1 - viewer] / 4, game._start_stage / 6]
    for f in range(2):
        start = 80 + f * 8
        # Battlefield selections are simultaneous. Sequential engine prompts
        # must not disclose the first player's private choice to the second.
        ident = game.fields[f] if all(game.fields) or f == viewer else None
        g[start:start + 7] = [float(game.controller[f] == viewer), float(game.controller[f] == 1 - viewer), float(game.showdown == f),
            float(ident == NAMES["Abandoned Hall"]), float(ident == NAMES["Sunken Temple"]), float(ident == NAMES["Targon's Peak"]), float(f in game.staged)]
    kinds = ["battlefield", "mulligan", "window", "priority", "cast_target", "cast_location", "cast_chain", "show_off", "payment", "optional_cost",
             "move_destination", "move_group", "trigger_order", "trigger_target", "legend_choose", "ready_runes", "rune_order", "discard", "predict", "guardian", "combat_target", "staged_order", "hide_location", "rune_target"]
    ability_names = ["equip", "fervent", "legend_ready", "legend_conquer", "temple", "peak", "scuttle_play", "scuttle_death", "hall", "tideturner", "evelynn_hidden", "edge_hidden", "vex_play", "adaptatron", "good_stuff_play", "good_stuff_hold", "deploy_kill", "peak_end"]
    card_names = [DEFINITIONS[k]["name"] for k in IDENTITIES]
    item_names = card_names + ability_names

    def item_features(item, target):
        if not item:
            return
        name = item["name"]
        if name not in item_names:
            raise ValueError(f"Unencoded chain item {name}")
        target[item_names.index(name)] = 1
        target[48:56] = [float(item["controller"] == viewer), float(item["kind"] == "spell"), float(item["kind"] == "ability"),
            item["base_energy"] / 12, item["base_power"] / 6, float(item.get("flow", False)),
            (game.relative_id(item["source"], viewer) + 1) / 80 if item["source"] is not None else 0, float(item["data"].get("hidden", False))]
        for index, cid in enumerate(item["targets"][:2]):
            target[56 + index] = (game.relative_id(cid, viewer) + 1) / 80
        target[58] = {"base": 0.25, "field0": 0.5, "field1": 0.75}.get(item["data"].get("destination"), 0)
        target[59] = float(item["data"].get("showoff", False))
        for index, choice in enumerate(item["data"].get("rune_targets", [])[:2]):
            slot = next((i for i, rune in enumerate(game.runes[choice["player"]]) if rune is choice["rune"]), None)
            target[60 + index] = -1 if slot is None else ((0 if choice["player"] == viewer else 12) + slot + 1) / 24

    if game.decision:
        d, ctx = game.decision, game.decision["context"]
        g[96 + kinds.index(d["kind"])] = 1
        announced = ctx.get("item") or next((e["item"] for e in ctx.get("then", []) if e.get("kind") == "finalize_item"), None)
        item_features(announced, g[128:192])
        selected = ctx.get("ids", [ctx["first"]] if "first" in ctx else [])
        for cid in selected:
            g[192 + game.relative_id(cid, viewer)] = 1
        if "destination" in ctx:
            g[272 + ("base", "field0", "field1").index(ctx["destination"])] = 1
        g[276] = ctx.get("left", 0) / 12
        g[288:292] = [ctx.get("energy", 0) / 12, ctx.get("power", {}).get("calm", 0) / 6,
                      ctx.get("power", {}).get("chaos", 0) / 6, ctx.get("rainbow", 0) / 6]
    # Top-of-chain first. All source/card/target information here is public.
    for index, item in enumerate(reversed(game.stack[-32:])):
        item_features(item, g[320 + index * 64:384 + index * 64])
    for index, item in enumerate(game.pending[:8]):
        item_features(item, g[2368 + index * 64:2432 + index * 64])
    if game.combat:
        c = game.combat
        g[2880:2884] = [float(c["attacker"] == viewer), float(c["defender"] == viewer),
                       c.get("remaining", {}).get(viewer, 0) / 30, c.get("remaining", {}).get(1 - viewer, 0) / 30]
        g[2884 + ["showdown", "assign", "damage_done", "result_pending", "ending"].index(c["stage"])] = 1
        for p, assignments in enumerate(c.get("assigned", [{}, {}])):
            for cid, damage in assignments.items():
                g[2896 + game.relative_id(cid, viewer)] = damage / 20
    # Ready-rune and resource action IDs refer to these public board slots.
    for relative, p in enumerate((viewer, 1 - viewer)):
        for index, rune in enumerate(game.runes[p]):
            start = 2976 + relative * 36 + index * 3
            g[start:start + 3] = [float(rune["domain"] == "calm"), float(rune["domain"] == "chaos"), float(rune["exhausted"])]
    if game.decision and game.decision["kind"] == "rune_order":
        in_transit = game.decision["context"]["domains"]
        g[277:280] = [float(game.to_move == viewer), in_transit.count("calm") / 6, in_transit.count("chaos") / 6]
    for relative, player in enumerate((viewer, 1 - viewer)):
        for index, domain in enumerate(game._known_rune_bottom[player]):
            g[3048 + relative * 12 + index] = 1 if domain == "calm" else -1
    for field in range(2):
        hidden = next((c for c in game.cards.values() if c["zone"] == f"hidden{field}"), None)
        start = 280 + field * 4
        if hidden:
            g[start:start + 4] = [1, float(hidden["owner"] == viewer), min(1, max(0, game.turn - hidden["hidden_turn"]) / 20),
                                  float(game._look_hidden_until[viewer] == game.turn)]
    if not np.isfinite(row).all():
        raise ValueError("Non-finite observation")
    return row
