"""Explicit card effects for the pinned list; no text-to-effect guessing.

Sources and equipment-granted text are frozen in verified-card-effects.json.
Unknown names fail closed. Legal choices and costs live in game.py.
"""
from .game import CARD, SKIP, YES, RulesError


def prepare_trigger(g, item):
    name, p, source, data = item["name"], item["controller"], item["source"], item["data"]
    if name == "hall":
        pool = g.units(p, f"field{data['field']}")
    elif name == "tideturner":
        pool = [cid for cid in g.units(p) if g.is_board(source) and g.card(cid)["zone"] != g.card(source)["zone"]]
    elif name == "evelynn_hidden":
        pool = [cid for cid in g.units(1 - p) if g.is_board(source) and g.card(source)["zone"].startswith("field") and g.card(cid)["zone"] != g.card(source)["zone"]]
    elif name == "edge_hidden":
        pool = g.units(p, f"field{data['field']}")
    elif name == "adaptatron":
        pool = g.gear()
    else:
        raise RulesError(f"Unimplemented targeted trigger {name}")
    pool = [cid for cid in pool if g.can_target(p, cid) and g._payment_plans(p, 0, {},
            int(g.card(cid)["owner"] != p and g.name(cid) in {"Irelia, Fervent", "Vex, Apathetic"}))]
    options = [(CARD + g.relative_id(cid, p), "Choose " + g.name(cid), cid) for cid in pool]
    # Edge's play trigger is mandatory but may have no legal target after a
    # preceding trigger/effect. The other printed abilities are optional.
    if name != "edge_hidden":
        options.insert(0, (SKIP, "Decline " + name, None))
    if options:
        g.prompt(p, "trigger_target", options, {"item": item})


def resolve(g, item):
    name, p, source, data = item["name"], item["controller"], item["source"], item["data"]
    targets = g.valid_targets(item)
    valid = set(targets)
    events = []
    if name == "fervent":
        if g.is_board(source) and g.card(source)["incarnation"] == data["incarnation"]:
            events.append({"kind": "might", "id": source, "delta": 1})
    elif name == "legend_ready":
        cid = data["unit"]
        if g.is_board(cid) and g.card(cid)["incarnation"] == data["incarnation"]:
            events.append({"kind": "ready", "id": cid, "actor": p})
    elif name == "legend_conquer":
        events.append({"kind": "ready_legend", "player": p})
    elif name == "temple":
        events.append({"kind": "draw", "player": p, "count": 1})
    elif name == "peak":
        if not g._end_event_fired:
            g._peak[p] += 2
    elif name == "peak_end":
        events.append({"kind": "ready_chosen_runes", "targets": data.get("rune_targets", [])})
    elif name in {"scuttle_play", "Find Your Center"}:
        events.append({"kind": "draw", "player": p, "count": 1})
        if name == "Find Your Center":
            events.append({"kind": "channel", "player": p, "count": 1, "exhausted": True})
    elif name == "scuttle_death":
        g.reveal_hand(1 - p, p)
        g.reveal_hidden(1 - p, p)
        g.add_xp(p, 1)
    elif name == "hall":
        if targets and g.card(targets[0])["owner"] == p and g.card(targets[0])["zone"] == f"field{data['field']}":
            events.append({"kind": "might", "id": targets[0], "delta": 1})
    elif name == "equip" or name == "edge_hidden":
        if targets and g.card(targets[0])["owner"] == p and (name != "edge_hidden" or g.card(targets[0])["zone"] == f"field{data['field']}"):
            events.append({"kind": "attach", "gear": source, "unit": targets[0]})
    elif name == "tideturner":
        if targets and g.is_board(source):
            target = targets[0]
            origin, dest = g.card(source)["zone"], g.card(target)["zone"]
            if g.card(target)["owner"] == p and origin != dest:
                events += [{"kind": "move", "ids": [source], "destination": dest, "actor": p},
                           {"kind": "move", "ids": [target], "destination": origin, "actor": p}]
    elif name == "evelynn_hidden":
        if targets and g.is_board(source) and g.card(source)["zone"].startswith("field") and g.card(targets[0])["zone"] != g.card(source)["zone"]:
            events.append({"kind": "move", "ids": targets[:1], "destination": g.card(source)["zone"], "actor": p})
    elif name == "vex_play":
        cid = data["unit"]
        if g.is_board(cid) and g.card(cid)["incarnation"] == data["incarnation"]:
            events.append({"kind": "stun", "id": cid, "blocked_player": data.get("player", g.card(cid)["owner"])})
    elif name == "adaptatron":
        if targets and targets[0] in g.gear():
            events += [{"kind": "kill", "id": targets[0]}, {"kind": "buff", "id": source}]
    elif name == "good_stuff_play":
        after = [{"kind": "draw", "player": p, "count": 3}]
        if g.hand(p):
            g.prompt(p, "discard", [(CARD + g.relative_id(cid, p), "Discard " + g.name(cid), cid) for cid in g.hand(p)], {"then": after})
        else:
            events += after
    elif name in {"good_stuff_hold", "deploy_kill"}:
        if g.is_board(source):
            events.append({"kind": "return" if name == "good_stuff_hold" else "kill", "id": source, "zone": "hand"})
    elif name in {"Defy", "Not So Fast", "Abandon"}:
        target = next((t for t in g._counter_targets(item) if t["serial"] == data["stack_target"]), None)
        if target:
            g.counter(target["serial"], to_hand=name == "Abandon")
        if name == "Abandon":
            events.append({"kind": "predict", "player": p})
    elif name == "Defiant Dance":
        for index, cid in enumerate(item["targets"]):
            if cid in valid:
                events.append({"kind": "might", "id": cid, "delta": 2 if index == 0 else -2})
    elif name in {"Discipline", "Battle Preparations", "Twilight Shroud"}:
        if targets:
            events.append({"kind": "might", "id": targets[0], "delta": 1 if name == "Twilight Shroud" else 2})
            if name == "Twilight Shroud":
                events.append({"kind": "untargetable", "id": targets[0]})
        if name == "Discipline":
            events.append({"kind": "draw", "player": p, "count": 1})
        if name == "Battle Preparations" and data.get("showoff"):
            events.append({"kind": "ready_chosen_runes", "targets": data.get("rune_targets", [])})
    elif name == "Hunker Down":
        if targets and g.card(targets[0])["owner"] == p:
            events += [{"kind": "ready", "id": targets[0], "actor": p}, {"kind": "immobile", "id": targets[0]}]
        events.append({"kind": "draw", "player": p, "count": 1})
    elif name in {"Charm", "Ride the Wind"}:
        if targets:
            cid, destination = targets[0], data["destination"]
            # A moved-to-the-selected-destination target is illegal for the
            # move instruction; a cannot-move replacement merely negates it.
            if destination != g.card(cid)["zone"]:
                events.append({"kind": "move", "ids": [cid], "destination": destination, "actor": p})
                if name == "Ride the Wind":
                    events.append({"kind": "ready", "id": cid, "actor": p})
    elif name == "Flash":
        events.append({"kind": "move", "ids": [cid for cid in targets if g.card(cid)["owner"] == p], "destination": "base", "actor": p})
    elif name == "Star-Crossed":
        for index, cid in enumerate(item["targets"]):
            if cid in valid and g.card(cid)["owner"] == (p if index == 0 else 1 - p):
                events.append({"kind": "return", "id": cid, "zone": "hand"})
    else:
        raise RulesError(f"No card effect implementation for {name!r}")
    g.schedule(events)


def choose(g, kind, player, value, context):
    return False


def event_effect(g, event):
    kind, cid = event["kind"], event.get("id")
    if kind in {"buff", "untargetable", "immobile"}:
        if g.is_board(cid):
            g.card(cid)[kind] = True
        return True
    return False
