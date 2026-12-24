"""Pinned-card interaction fixtures, deterministic replay and privacy invariants."""
import collections
import random
import unittest

import numpy as np

from riftbound_zero.game import Game, NAMES, PASS, PLAY, FLOW, HIDDEN, EQUIP, YES, SKIP, RulesError
from riftbound_zero.combat import assignment_choices, combat_power
from riftbound_zero.effects import resolve


FIELDS = ["Sunken Temple", "Targon's Peak"]


def fresh(seed=3):
    g = Game(seed, {"battlefields": FIELDS, "record_trace": False})
    g.step(16)
    g.step(16)
    g.pools = [{"energy": 20, "calm": 10, "chaos": 10} for _ in range(2)]
    return g


def place(g, name, player=0, zone="base", *, exhausted=False, sideboard=False):
    cid = next((k for k, c in g.cards.items() if c["owner"] == player and g.name(k) == name and c["zone"] not in {"base", "field0", "field1"}), None)
    if cid is None:
        if not sideboard:
            raise AssertionError("No unused card " + name)
        cid = next(k for k, c in g.cards.items() if c["owner"] == player and c["zone"] == "deck")
        g.card(cid)["id"] = NAMES[name]
    if cid in g.deck[player]:
        g.deck[player].remove(cid)
    g.card(cid).update(zone=zone, exhausted=exhausted)
    if zone == "hand":
        g.card(cid)["known_to"].add(player)
    return cid


def choose_payload(g, payload):
    action = next(a for a, _, v in g.decision["options"] if v == payload)
    g.step(action)


def cast(g, cid, targets=(), *, destination=None, showoff=None, hidden=False, flow=False, runes=()):
    p = g.card(cid)["owner"]
    g.decision = None
    g._ask_window(p, priority=bool(g.stack))
    g.step((HIDDEN if hidden else FLOW if flow else PLAY) + cid % 40)
    target_index, rune_index = 0, 0
    while g.decision and g.decision["kind"] in {"cast_target", "cast_location", "show_off", "payment", "rune_order", "rune_target"}:
        kind = g.decision["kind"]
        if kind == "cast_target":
            if target_index < len(targets):
                choose_payload(g, targets[target_index])
                target_index += 1
            else:
                choose_payload(g, None)
        elif kind == "cast_location":
            choose_payload(g, destination or "base")
        elif kind == "show_off":
            choose_payload(g, showoff)
        elif kind == "rune_target":
            if rune_index < len(runes):
                owner, index = runes[rune_index]
                g.step(1500 + (0 if owner == p else 12) + index)
                rune_index += 1
            else:
                g.step(YES)
        else:
            g.step(g.legal()[0])


def settle(g, *, use_legend=False, stop_at_window=True):
    for _ in range(300):
        if g.over:
            return
        d = g.decision
        if stop_at_window and d["kind"] == "window":
            return
        if d["kind"] == "legend_choose":
            g.step(YES if use_legend else SKIP)
        elif d["kind"] in {"optional_cost", "trigger_target"} and SKIP in g.legal():
            g.step(SKIP)
        elif d["kind"] == "priority":
            g.step(PASS)
        else:
            g.step(g.legal()[0])
    raise AssertionError("Fixture failed to settle")


class SetupAndInformationTests(unittest.TestCase):
    def test_exact_decks_champion_mulligan_and_first_channel(self):
        g = Game(41, {"battlefields": FIELDS, "record_trace": False})
        for p in (0, 1):
            self.assertEqual(len(g.hand(p)), 4)
            self.assertEqual(len(g.deck[p]), 35)
            self.assertEqual(g.card(p * 40 + 39)["zone"], "champion")
        selected = g.hand(0)[:2]
        # Find the mask matching those two hand cards.
        choose_payload(g, selected)
        self.assertTrue(set(selected).isdisjoint(g.hand(0)))
        self.assertEqual(set(g.deck[0][-2:]), set(selected))
        g.step(16)
        self.assertEqual(len(g.hand(0)), 5)
        self.assertEqual(len(g.runes[0]), 2)
        g.step(1)
        self.assertEqual(len(g.hand(1)), 5)
        self.assertEqual(len(g.runes[1]), 3)

    def test_simultaneous_battlefield_choice_hides_first_selection(self):
        a, b = Game(2), Game(2)
        a.step(40)
        b.step(42)
        self.assertEqual(a.to_move, 1)
        np.testing.assert_array_equal(a.encode(1), b.encode(1))

    def test_two_card_mulligan_bottom_group_has_no_oracle_order(self):
        g = Game(13, {"battlefields": FIELDS, "record_trace": False})
        g.step(19)  # replace initial hand slots 0 and 1
        group = g._bottom_groups[0][0]
        before = g.encode(0)
        self.assertEqual(len(group), 2)
        positions = [g.encode(0)[g.relative_id(cid, 0) * 64 + 53] for cid in group]
        self.assertEqual(positions[0], positions[1])
        sampled = set()
        for seed in range(12):
            h = g.clone()
            h.determinize(0, seed)
            sampled.add(tuple(h.deck[0][-2:]))
            np.testing.assert_array_equal(before, h.encode(0))
        self.assertEqual(len(sampled), 2)

    def test_predict_on_unordered_bottom_group_never_duplicates_a_card(self):
        g = Game(13, {"battlefields": FIELDS, "record_trace": False})
        g.step(19)
        group = set(g._bottom_groups[0][0])
        for cid in list(g.deck[0]):
            if cid not in group:
                g.card(cid)["zone"] = "banish"
        g.deck[0] = [cid for cid in g.deck[0] if cid in group]
        g.predict(0)
        before = g.encode(0)
        for seed in range(6):
            h = g.clone()
            h.determinize(0, seed)
            self.assertEqual(len(h.deck[0]), 2)
            self.assertEqual(set(h.deck[0]), group)
            np.testing.assert_array_equal(before, h.encode(0))

    def test_public_recycled_rune_order_is_retained_and_consumed(self):
        g = fresh()
        g.runes[0] = [{"domain": "calm", "exhausted": True}, {"domain": "chaos", "exhausted": True}]
        g.rune_deck[0] = ["calm"] * 5 + ["chaos"] * 5
        g._window_action(0, {"type": "rune_power", "index": 0})
        g._window_action(0, {"type": "rune_power", "index": 0})
        self.assertEqual(g._known_rune_bottom[0], ["calm", "chaos"])
        for seed in range(8):
            h = g.clone()
            h.determinize(1, seed)
            self.assertEqual(h.rune_deck[0][-2:], ["calm", "chaos"])
        g.channel(0, 12)
        self.assertEqual([r["domain"] for r in g.runes[0]][-2:], ["calm", "chaos"])
        self.assertEqual(g._known_rune_bottom[0], [])

    def test_hidden_resampling_keeps_root_information_and_pool_counts(self):
        rng = random.Random(14)
        for seed in range(6):
            g = Game(seed, {"record_trace": False})
            for step in range(400):
                if g.over:
                    break
                if step % 13 == 0:
                    observation = g.encode(g.to_move)
                    inventories = [collections.Counter(c["id"] for c in g.cards.values() if c["owner"] == p) for p in (0, 1)]
                    for sample in range(2):
                        h = g.clone()
                        h.determinize(g.to_move, sample)
                        np.testing.assert_array_equal(observation, h.encode(g.to_move))
                        self.assertEqual(g.legal(), h.legal())
                        self.assertEqual(inventories, [collections.Counter(c["id"] for c in h.cards.values() if c["owner"] == p) for p in (0, 1)])
                g.step(rng.choice(g.legal()))

    def test_revelation_keys_split_same_legal_ids_when_a_private_draw_differs(self):
        g = fresh()
        a = next(cid for cid in g.deck[0] if g.name(cid) == "Scuttle Crab")
        b = next(cid for cid in g.deck[0] if g.name(cid) == "Tideturner")
        g.deck[0].remove(a)
        g.deck[0].insert(0, a)
        h = g.clone()
        h.card(a)["id"], h.card(b)["id"] = h.card(b)["id"], h.card(a)["id"]
        self.assertEqual(g.observation_key(0), h.observation_key(0))
        g.draw(0)
        h.draw(0)
        g._ask_window(0)
        h._ask_window(0)
        self.assertEqual(g.legal(), h.legal())
        self.assertNotEqual(g.observation_key(0), h.observation_key(0))
        # An opponent who did not see that draw receives no identity key.
        self.assertEqual(g.observation_key(1), h.observation_key(1))

    def test_seeded_action_replay_is_exact_and_clone_independent(self):
        a, b, rng = Game(173, {"record_trace": False}), Game(173, {"record_trace": False}), random.Random(9)
        for _ in range(600):
            self.assertEqual(a.legal(), b.legal())
            np.testing.assert_array_equal(a.encode(a.to_move), b.encode(b.to_move))
            if a.over:
                break
            action = rng.choice(a.legal())
            a.step(action)
            b.step(action)
        self.assertTrue(a.over)
        self.assertEqual(a.result(), b.result())
        h = fresh()
        c = h.clone()
        c.scores[0] = 3
        self.assertEqual(h.scores[0], 0)

    def test_unknown_action_and_unknown_configuration_rejected(self):
        g = Game()
        for action in (True, 40.0, -1, 2048):
            with self.assertRaises(RulesError):
                g.step(action)
        with self.assertRaises(ValueError):
            Game(config={"ignore_costs": True})


class IreliaAndEquipmentTests(unittest.TestCase):
    def test_choosing_ready_irelia_still_triggers_once(self):
        g = fresh()
        i = place(g, "Irelia, Fervent")
        spell = place(g, "Discipline", zone="hand")
        before = len(g.hand(0))
        cast(g, spell, [i])
        settle(g)
        self.assertEqual(g.card(i)["temp"], 3)
        self.assertEqual(len(g.hand(0)), before)
        self.assertFalse(g.card(i)["exhausted"])

    def test_choosing_exhausted_irelia_and_legend_ready_are_two_triggers(self):
        g = fresh()
        i = place(g, "Irelia, Fervent", exhausted=True)
        spell = place(g, "Discipline", zone="hand")
        cast(g, spell, [i])
        settle(g, use_legend=True)
        self.assertEqual(g.card(i)["temp"], 4)
        self.assertTrue(g.legends[0]["exhausted"])
        self.assertFalse(g.card(i)["exhausted"])

    def test_hunker_ready_draw_and_cannot_move(self):
        g = fresh()
        i = place(g, "Irelia, Fervent", exhausted=True)
        s = place(g, "Hunker Down", zone="hand")
        cast(g, s, [i])
        settle(g)
        self.assertEqual(g.card(i)["temp"], 2)
        self.assertFalse(g.card(i)["exhausted"])
        self.assertTrue(g.card(i)["immobile"])
        self.assertEqual(g.destinations(i, actor=0), [])

    def test_counter_original_spell_preserves_separate_choose_trigger(self):
        g = fresh()
        i = place(g, "Irelia, Fervent")
        discipline = place(g, "Discipline", zone="hand")
        defy = place(g, "Defy", 1, "hand")
        before = len(g.hand(0))
        cast(g, discipline, [i])
        while g.decision["kind"] != "priority":
            g.step(SKIP if SKIP in g.legal() else g.legal()[0])
        original = next(t for t in g.stack if t["name"] == "Discipline")["serial"]
        if g.to_move == 0:
            g.step(PASS)
        g.step(PLAY + defy % 40)
        choose_payload(g, original)
        settle(g)
        self.assertEqual(g.card(i)["temp"], 1)
        self.assertEqual(g.card(discipline)["zone"], "trash")
        self.assertEqual(len(g.hand(0)), before - 1)

    def test_enemy_choose_adds_deflect_but_no_own_choose_trigger(self):
        g = fresh()
        i = place(g, "Irelia, Fervent", 1)
        s = place(g, "Discipline", zone="hand")
        item = g._item("Discipline", 0, s, [i], kind="spell")
        self.assertEqual(g._cost(item), (2, {"calm": 0}, 1))
        cast(g, s, [i])
        settle(g)
        self.assertEqual(g.card(i)["temp"], 2)

    def test_guardian_angel_mandatory_death_replacement_recalls_even_immobile(self):
        g = fresh()
        i = place(g, "Irelia, Fervent", zone="field0")
        gear = place(g, "Guardian Angel")
        g.attach(gear, i)
        g.card(i).update(damage=7, immobile=True)
        g.decision = None
        g._advance()
        self.assertEqual(g.card(i)["zone"], "base")
        self.assertEqual(g.card(i)["damage"], 0)
        self.assertTrue(g.card(i)["exhausted"])
        self.assertEqual(g.card(gear)["zone"], "trash")

    def test_boots_equip_across_locations_and_ganking(self):
        g = fresh()
        i = place(g, "Irelia, Fervent", zone="field0")
        gear = place(g, "Boots of Swiftness")
        g.controller[0] = 0
        self.assertEqual(g.destinations(i, True), ["base"])
        g._ask_window(0)
        g.step(EQUIP + gear % 40)
        choose_payload(g, i)
        settle(g)
        self.assertEqual(g.card(gear)["zone"], "field0")
        self.assertEqual(g.card(gear)["attached_to"], i)
        self.assertIn("field1", g.destinations(i, True))
        self.assertEqual(g.might(i), 7)  # 4 + Boots2 + choose1

    def test_hidden_edge_recalls_before_trigger_then_attaches(self):
        g = fresh()
        i = place(g, "Irelia, Fervent", zone="field0")
        gear = place(g, "Edge of Night", zone="hidden0")
        g.controller[0] = 0
        g.card(gear)["hidden_turn"] = g.turn - 1
        cast(g, gear, hidden=True, destination="field0")
        self.assertEqual(g.decision["kind"], "trigger_target")
        self.assertEqual(g.card(gear)["zone"], "base")
        choose_payload(g, i)
        settle(g)
        self.assertEqual(g.card(gear)["attached_to"], i)
        self.assertEqual(g.card(gear)["zone"], "field0")

    def test_attached_equipment_equip_rules_text_is_inactive(self):
        g = fresh()
        i = place(g, "Irelia, Fervent")
        other = place(g, "Scuttle Crab")
        gear = place(g, "Boots of Swiftness")
        g.attach(gear, i)
        g._ask_window(0)
        self.assertNotIn(EQUIP + gear % 40, g.legal())


class CardEffectTests(unittest.TestCase):
    def test_untargetable_opponent_excluded_and_flow_banishes(self):
        g = fresh()
        unit = place(g, "Irelia, Fervent")
        spell = place(g, "Twilight Shroud", zone="trash")
        cast(g, spell, [unit], flow=True)
        settle(g)
        self.assertEqual(g.card(spell)["zone"], "banish")
        self.assertTrue(g.card(unit)["untargetable"])
        self.assertFalse(g.can_target(1, unit))
        self.assertTrue(g.can_target(0, unit))

    def test_discipline_draw_is_independent_of_invalid_target(self):
        g = fresh()
        i = place(g, "Irelia, Fervent")
        spell = place(g, "Discipline", zone="hand")
        cast(g, spell, [i])
        before = len(g.hand(0))
        g.return_card(i, "hand")
        settle(g)
        self.assertEqual(len(g.hand(0)), before + 2)
        self.assertEqual(g.card(i)["temp"], 0)

    def test_ride_wind_negated_move_can_ready_but_invalid_destination_cannot(self):
        g = fresh()
        i = place(g, "Irelia, Fervent", exhausted=True)
        g.card(i)["immobile"] = True
        item = g._item("Ride the Wind", 0, place(g, "Ride the Wind", zone="hand"), [i], {"destination": "field0"}, kind="spell")
        item["refs"] = {i: g.card(i)["incarnation"]}
        g.decision = None
        resolve(g, item)
        g._advance()
        settle(g)
        self.assertEqual(g.card(i)["zone"], "base")
        self.assertFalse(g.card(i)["exhausted"])
        g.card(i)["exhausted"] = True
        item["data"]["destination"] = "base"
        resolve(g, item)
        self.assertFalse(any(e["kind"] == "ready" for e in g.events))

    def test_tideturner_target_must_be_controlled_and_at_another_location(self):
        g = fresh()
        own = place(g, "Irelia, Fervent", zone="field0")
        other = place(g, "Scuttle Crab", 1, "field1")
        tideturner = place(g, "Tideturner", zone="hand")
        g.controller = [0, 1]
        cast(g, tideturner, destination="base")
        self.assertEqual(g.decision["kind"], "trigger_target")
        choices = [v for _, _, v in g.decision["options"]]
        self.assertIn(own, choices)
        self.assertNotIn(other, choices)
        choose_payload(g, own)
        settle(g)
        self.assertEqual(g.card(tideturner)["zone"], "field0")
        self.assertEqual(g.card(own)["zone"], "base")

    def test_vex_stuns_played_enemy_unit_without_targeting_it(self):
        g = fresh()
        place(g, "Vex, Apathetic", 1, "field1")
        g.controller[1] = 1
        crab = place(g, "Scuttle Crab", zone="hand")
        before = len(g.hand(0))
        cast(g, crab, destination="base")
        settle(g)
        self.assertTrue(g.card(crab)["stun"])
        self.assertIn(0, g.card(crab)["move_blocked_by"])
        self.assertEqual(len(g.hand(0)), before)

    def test_good_stuff_is_chaos_deploy_discards_then_draws(self):
        g = fresh()
        s = place(g, "The Good Stuff", zone="hand")
        self.assertEqual(g.defn(s)["domains"], ["Chaos"])
        before = len(g.hand(0))
        cast(g, s, destination="field1")
        while g.decision["kind"] != "discard":
            g.step(PASS if g.decision["kind"] == "priority" else g.legal()[0])
        g.step(g.legal()[0])
        settle(g)
        self.assertEqual(g.card(s)["zone"], "field1")
        self.assertEqual(len(g.hand(0)), before + 1)
        self.assertNotIn(s, [k for k in g.gear() if g.defn(k).get("equipment")])

    def test_good_stuff_hold_returns_and_enemy_hold_kills(self):
        for name, zone in (("good_stuff_hold", "hand"), ("deploy_kill", "trash")):
            g = fresh()
            s = place(g, "The Good Stuff", zone="field1")
            resolve(g, g._item(name, 0, s))
            g.decision = None
            g._advance()
            self.assertEqual(g.card(s)["zone"], zone)

    def test_hall_trigger_belongs_to_spell_player(self):
        g = fresh()
        g.fields[0] = NAMES["Abandoned Hall"]
        a = place(g, "Irelia, Fervent", 0, "field0")
        b = place(g, "Irelia, Fervent", 1, "field0")
        g.controller[0], g.showdown, g.mode = 1, 0, "showdown"
        g.pending.clear()
        g.add_trigger("hall", 0, None, data={"field": 0})
        g.decision = None
        g._advance()
        self.assertEqual(g.to_move, 0)
        choices = [v for _, _, v in g.decision["options"]]
        self.assertIn(a, choices)
        self.assertNotIn(b, choices)

    def test_battle_preparations_showoff_readies_up_to_two(self):
        g = fresh()
        i = place(g, "Irelia, Fervent")
        gear = place(g, "Boots of Swiftness", zone="hand")
        spell = place(g, "Battle Preparations", zone="hand")
        g.runes[0] = [{"domain": "calm", "exhausted": True} for _ in range(3)]
        cast(g, spell, [i], showoff=gear, runes=[(0, 0), (0, 1)])
        settle(g)
        self.assertEqual(sum(not r["exhausted"] for r in g.runes[0]), 2)

    def test_abandon_counters_to_hand_and_predict_is_private(self):
        g = fresh()
        i = place(g, "Irelia, Fervent")
        spell = place(g, "Discipline", zone="hand")
        abandon = place(g, "Abandon", 1, "hand", sideboard=True)
        cast(g, spell, [i])
        while g.decision["kind"] != "priority":
            g.step(SKIP if SKIP in g.legal() else g.legal()[0])
        original = next(t["serial"] for t in g.stack if t["name"] == "Discipline")
        if g.to_move == 0:
            g.step(PASS)
        g.step(PLAY + abandon % 40)
        choose_payload(g, original)
        for _ in range(80):
            if g.decision["kind"] == "predict":
                break
            g.step(PASS if g.decision["kind"] == "priority" else SKIP if SKIP in g.legal() else g.legal()[0])
        self.assertEqual(g.decision["kind"], "predict")
        self.assertEqual(g.card(spell)["zone"], "hand")
        top = g.deck[1][0]
        # Only the deciding owner learns the card inspected by Predict.
        self.assertIn(top, g._known_top[1])
        self.assertFalse(0 in g.card(top)["known_to"])


class CombatAndEndTests(unittest.TestCase):
    def test_zero_might_survives_zero_damage_and_dies_to_one(self):
        g = fresh()
        crab = place(g, "Scuttle Crab")
        g.decision = None
        g._advance()
        self.assertIn(crab, g.units())
        g.card(crab)["damage"] = 1
        g.decision = None
        g._advance()
        settle(g)
        self.assertEqual(g.card(crab)["zone"], "trash")
        self.assertEqual(g.xp[0], 1)

    def test_lethal_first_backline_and_zero_might_assignment(self):
        targets = [{"id": 1, "might": 0, "damage": 0}, {"id": 2, "might": 2, "damage": 1}, {"id": 3, "might": 2, "damage": 0, "backline": True}]
        self.assertEqual(assignment_choices(targets, 3), [{"id": 1, "amount": 1}, {"id": 2, "amount": 1}])
        self.assertEqual(assignment_choices(targets, 2, {1: 1, 2: 1}), [{"id": 3, "amount": 2}])

    def test_orianna_shield_gear_condition_and_stun(self):
        g = fresh()
        ori = place(g, "Orianna, Exquisite", 1, "field0")
        g.combat = {"field": 0, "attacker": 0, "defender": 1}
        self.assertEqual(g.might(ori), 5)
        self.assertEqual(combat_power([{"might": g.might(ori), "orianna": True}]), 0)
        place(g, "The Good Stuff", 1, "field0")
        self.assertEqual(combat_power([{"might": g.might(ori), "orianna": True, "friendly_gear_here": bool(g.gear(1, "field0"))}]), 5)
        self.assertEqual(combat_power([{"might": 100, "stunned": True}]), 0)

    def test_combat_damage_is_simultaneous(self):
        g = fresh()
        a = place(g, "Vex, Apathetic", 0, "field0")
        b = place(g, "Vex, Apathetic", 1, "field0")
        g.controller[0], g.staged[0] = 1, 0
        g._open_showdown(0)
        g._end_showdown()
        g.decision = None
        g._advance()
        settle(g)
        self.assertEqual(g.card(a)["zone"], "trash")
        self.assertEqual(g.card(b)["zone"], "trash")
        self.assertIsNone(g.controller[0])

    def test_combat_cleanup_recalls_before_death_trigger_priority(self):
        g = fresh()
        attacker = place(g, "Vex, Apathetic", 0, "field0")
        crab = place(g, "Scuttle Crab", 1, "field0")
        defender = place(g, "Irelia, Fervent", 1, "field0")
        g.controller[0] = 1
        g._contest_player = 0
        g.showdown, g.mode = 0, "showdown"
        g.combat = {"field": 0, "attacker": 0, "defender": 1, "stage": "damage_done"}
        g.card(crab)["damage"] = 1
        g.card(attacker)["damage"] = 1
        g.decision = None
        g._advance()
        self.assertEqual(g.decision["kind"], "priority")
        self.assertEqual(g.card(attacker)["zone"], "base")
        self.assertEqual(g.card(attacker)["damage"], 0)
        self.assertTrue(any(t["name"] == "scuttle_death" for t in g.stack))

    def test_defending_orianna_retains_shield_when_temple_conquer_triggers(self):
        g = fresh()
        orianna = place(g, "Orianna, Exquisite", 1, "field0")
        gear = place(g, "The Good Stuff", 1, "field0")
        g.controller[0] = 0
        g._contest_player = 0
        g.showdown, g.mode = 0, "showdown"
        g.combat = {"field": 0, "attacker": 0, "defender": 1, "stage": "result_pending"}
        g.decision = None
        g._advance()
        self.assertTrue(g.combat is not None)
        self.assertEqual(g.might(orianna), 5)
        names = [t["name"] for t in g.pending] + [t["name"] for t in g.stack]
        if g.decision["kind"] == "trigger_order":
            names += [g.pending[v]["name"] for _, _, v in g.decision["options"]]
        self.assertIn("temple", names)

    def test_final_conquest_after_hold_can_win_otherwise_draws(self):
        for earlier_hold in (False, True):
            g = fresh()
            g.scores[0] = 7
            if earlier_hold:
                g.scored[0] = {"field0"}
            before = len(g.hand(0))
            g._score(0, 1, "conquer")
            self.assertEqual(g.scores[0], 8 if earlier_hold else 7)
            self.assertEqual(len(g.hand(0)), before if earlier_hold else before + 1)
            g._cleanup()
            self.assertEqual(g.over, earlier_hold)
            g._score(0, 1, "conquer")
            self.assertEqual(len(g.hand(0)), before if earlier_hold else before + 1)

    def test_peak_end_effect_is_a_chain_item_with_response_priority(self):
        g = fresh()
        g._peak[0] = 2
        g._ask_window(0)
        g.step(1)
        self.assertEqual(g.decision["kind"], "rune_target")
        g.step(YES)
        self.assertEqual(g.decision["kind"], "priority")
        self.assertEqual(g.stack[-1]["name"], "peak_end")
        self.assertEqual(g.turn, 1)
        self.assertTrue(g._ending)

    def test_burn_out_recycles_trash_awards_opponent_and_completes_draw(self):
        g = fresh()
        for cid in list(g.deck[0]):
            g.card(cid)["zone"] = "banish"
        g.deck[0].clear()
        cid = place(g, "Discipline", zone="trash")
        before = len(g.hand(0))
        g.draw(0, 1)
        self.assertEqual(g.scores[1], 1)
        self.assertEqual(g.card(cid)["zone"], "hand")
        self.assertEqual(len(g.hand(0)), before + 1)

    def test_empty_burn_out_repeats_until_real_victory(self):
        g = fresh()
        for cid in list(g.deck[0]):
            g.card(cid)["zone"] = "banish"
        g.deck[0].clear()
        g.draw(0, 1)
        self.assertTrue(g.over)
        self.assertEqual(g.result(), [0, 1])

    def test_hidden_has_next_turn_delay_and_lost_control_reveals_to_trash(self):
        g = fresh()
        i = place(g, "Irelia, Fervent", zone="field0")
        hidden = place(g, "Edge of Night", zone="hidden0")
        g.controller[0] = 0
        g.card(hidden)["hidden_turn"] = g.turn
        g._ask_window(0)
        self.assertNotIn(HIDDEN + hidden % 40, g.legal())
        g.return_card(i, "hand")
        g.decision = None
        g._advance()
        self.assertEqual(g.card(hidden)["zone"], "trash")
        self.assertEqual(g.card(hidden)["known_to"], {0, 1})


if __name__ == "__main__":
    unittest.main()
