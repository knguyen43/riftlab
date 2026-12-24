"""FAQ-first behavioral conformance for the complete supplied mirror pool.

Expectations come from the cited FAQ/core clauses, not generated engine output.
The source manifest and finite coverage boundaries live in research/audit/.
"""
import itertools
import unittest

import numpy as np

from riftbound_zero.game import Game, NAMES, DEFINITIONS, PASS, YES, SKIP
from riftbound_zero.effects import resolve
from riftbound_zero.combat import combat_power, assignment_choices
from test_game import fresh, place, cast, choose_payload, settle


UNITS = ("Irelia, Fervent", "Evelynn, Entrancing", "Orianna, Exquisite", "Scuttle Crab",
         "Tideturner", "Vex, Apathetic", "Adaptatron")
EQUIPMENT = ("Boots of Swiftness", "Guardian Angel", "Edge of Night")
SPELLS = ("Battle Preparations", "Charm", "Defiant Dance", "Defy", "Discipline",
          "Find Your Center", "Flash", "Hunker Down", "Ride the Wind", "Twilight Shroud",
          "Abandon", "Not So Fast", "Star-Crossed")


def add(g, name, p=0, zone="base", **kwargs):
    allocated = getattr(g, "_fixture_allocated", set())
    g._fixture_allocated = allocated
    cid = next((k for k, c in g.cards.items() if c["owner"] == p and k not in allocated and g.name(k) == name and c["zone"] not in {"base", "field0", "field1"}), None)
    if cid is None:
        cid = next(k for k in g.deck[p] if k not in allocated)
        g.card(cid)["id"] = NAMES[name]
    if cid in g.deck[p]:
        g.deck[p].remove(cid)
    g.card(cid).update(zone=zone, exhausted=kwargs.get("exhausted", False))
    if zone == "hand":
        g.card(cid)["known_to"].add(p)
    allocated.add(cid)
    return cid


def item(g, name, p=0, targets=(), **data):
    source = add(g, name, p, "hand")
    kind = "spell" if name in SPELLS else "permanent"
    return g._item(name, p, source, targets, data=data, kind=kind)


def clean_board(g):
    # Fixtures place cards explicitly; deck/hand/champion are otherwise intact.
    g.pending.clear()
    g.events.clear()
    g.stack.clear()
    g.decision = None
    g._chain_active = False


class FAQConformance(unittest.TestCase):
    def test_peak_selects_runes_before_response_priority(self):
        """CR355.5.b/355.10/383: delayed trigger targets are chosen at finalization."""
        for p in (0, 1):
            with self.subTest(player=p):
                g = fresh()
                clean_board(g)
                g.runes = [[{"domain": "calm", "exhausted": False}], [{"domain": "chaos", "exhausted": True}]]
                trigger = g._item("peak_end", p)
                g._prepare_trigger(trigger)
                self.assertEqual(g.decision["kind"], "rune_target")
                choices = [v for _, _, v in g.decision["options"] if v is not None]
                self.assertEqual({v["player"] for v in choices}, {0, 1})
                self.assertTrue(any(not v["rune"]["exhausted"] for v in choices))

    def test_faq_tideturner_vex_trigger_order_both_turn_players(self):
        """FAQ Vex; CR383.3.d.1/359.3.e.14.b: APNAP and negated first move."""
        for turn_player in (0, 1):
            with self.subTest(turn_player=turn_player):
                g = fresh()
                g.current_turn_player = turn_player
                g.fields[0] = NAMES["Sunken Temple"]
                vex = add(g, "Vex, Apathetic", 0, "field1")
                target = add(g, "Scuttle Crab", 1, "base")
                tide = add(g, "Tideturner", 1, "hidden0")
                g.card(tide)["hidden_turn"] = g.turn - 1
                g.controller[0] = 1
                # Keep the face-down source field controlled independently of Tide.
                add(g, "Orianna, Exquisite", 1, "field0")
                opening = item(g, "Find Your Center", turn_player)
                g.card(opening["source"])["zone"] = "chain"
                g.stack.append(opening)
                g._chain_active = True
                cast(g, tide, hidden=True, destination="field0")
                for _ in range(100):
                    d = g.decision
                    if d["kind"] == "trigger_target":
                        choose_payload(g, target)
                    elif d["kind"] == "legend_choose":
                        g.step(SKIP)
                    elif d["kind"] == "priority":
                        g.step(PASS)
                    elif d["kind"] == "window":
                        break
                    else:
                        g.step(g.legal()[0])
                self.assertEqual(g.card(target)["zone"], "field0")
                self.assertEqual(g.card(tide)["zone"], "base" if turn_player == 0 else "field0")
                self.assertTrue(g.card(tide)["stun"])

    def test_faq_flash_targets_base_and_immobile_friendlies(self):
        """FAQ Flash; CR355.9/355.10/448.1: fixed destination doesn't restrict target."""
        for p, name, zone, immobile in itertools.product((0, 1), UNITS, ("base", "field0", "field1"), (False, True)):
            with self.subTest(p=p, unit=name, zone=zone, immobile=immobile):
                g = fresh()
                cid = add(g, name, p, zone)
                g.card(cid)["immobile"] = immobile
                self.assertIn(cid, g._card_targets(item(g, "Flash", p)))

    def test_faq_flash_base_choice_triggers_fervent_without_moving(self):
        """FAQ Flash + Irelia Fervent; CR383.4.b: choosing and moving differ."""
        g = fresh()
        fervent = add(g, "Irelia, Fervent", zone="base")
        spell = add(g, "Flash", zone="hand")
        cast(g, spell, [fervent])
        settle(g)
        self.assertEqual(g.card(fervent)["zone"], "base")
        self.assertEqual(g.might(fervent), 5)

    def test_faq_vex_blocks_only_the_unit_player(self):
        """FAQ Vex (Charm example); CR412.1: restrictions identify an actor."""
        for p, name in itertools.product((0, 1), UNITS):
            with self.subTest(player=p, unit=name):
                g = fresh()
                cid = add(g, name, p, "base")
                vex = add(g, "Vex, Apathetic", 1 - p, "field0")
                trigger = g._item("vex_play", 1 - p, vex, data={"unit": cid, "incarnation": g.card(cid)["incarnation"], "player": p})
                resolve(g, trigger)
                while g.events:
                    g._event(g.events.pop(0))
                g.move([cid], "field1", p)
                self.assertEqual(g.card(cid)["zone"], "base")
                g.move([cid], "field1", 1 - p)
                self.assertEqual(g.card(cid)["zone"], "field1")
                self.assertTrue(g.card(cid)["stun"])

    def test_faq_vex_still_applies_after_its_source_leaves(self):
        """FAQ Star-Crossed/Vex; CR407.5: already finalized abilities survive."""
        g = fresh()
        target = add(g, "Irelia, Fervent", 1, "base")
        vex = add(g, "Vex, Apathetic", 0, "field0")
        trigger = g._item("vex_play", 0, vex, data={"unit": target, "incarnation": g.card(target)["incarnation"], "player": 1})
        g.return_card(vex, "hand")
        resolve(g, trigger)
        while g.events:
            g._event(g.events.pop(0))
        self.assertTrue(g.card(target)["stun"])

    def test_faq_hall_is_absent_before_spell_resolution(self):
        """FAQ Hall; CR420.4.a: choosing triggers precede spell resolution, Hall does not."""
        for p in (0, 1):
            with self.subTest(player=p):
                g = fresh()
                g.fields[0] = NAMES["Abandoned Hall"]
                cid = add(g, "Scuttle Crab", p, "field0")
                spell = item(g, "Discipline", p, [cid])
                g._finalize_item(spell)
                self.assertFalse(any(t["name"] == "hall" for t in g.pending))

    def test_faq_countered_spell_does_not_trigger_hall(self):
        """FAQ Hall; CR420.4.a.1: a countered spell was never played for this trigger."""
        g = fresh()
        g.fields[0] = NAMES["Abandoned Hall"]
        cid = add(g, "Scuttle Crab", 0, "field0")
        spell = item(g, "Discipline", 0, [cid])
        g._finalize_item(spell)
        g.counter(spell["serial"])
        self.assertFalse(any(t["name"] == "hall" for t in g.pending))

    def test_faq_hall_sees_units_moved_in_by_the_resolving_spell(self):
        """FAQ Hall movement ruling; target pool is determined after resolution."""
        g = fresh()
        g.fields[0] = NAMES["Abandoned Hall"]
        cid = add(g, "Scuttle Crab", 0, "base")
        spell = item(g, "Ride the Wind", 0, [cid], destination="field0")
        g._finalize_item(spell)
        g.pending.clear()  # decline unrelated Blade Dancer targeting trigger
        g.stack.remove(spell)
        g._resolve_item(spell)
        while g.events:
            g._event(g.events.pop(0))
        hall = next((t for t in g.pending if t["name"] == "hall"), None)
        self.assertIsNotNone(hall)
        g._prepare_trigger(hall)
        self.assertIn(cid, [v for _, _, v in g.decision["options"]])

    def test_faq_abandon_banishes_flow_spell(self):
        """FAQ Abandon; CR829.1.b.1: Flow replaces every departure from the chain."""
        for p in (0, 1):
            with self.subTest(player=p):
                g = fresh()
                cid = add(g, "Twilight Shroud", p, "chain")
                spell = g._item("Twilight Shroud", p, cid, kind="spell", flow=True)
                g.stack.append(spell)
                g.counter(spell["serial"], to_hand=True)
                self.assertEqual(g.card(cid)["zone"], "banish")

    def test_faq_star_crossed_resolves_remaining_target(self):
        """FAQ Star-Crossed; CR359.3.e.2/e.8: each target remains independent."""
        for p, missing in itertools.product((0, 1), (0, 1)):
            with self.subTest(player=p, missing=missing):
                g = fresh()
                targets = [add(g, "Scuttle Crab", p), add(g, "Tideturner", 1 - p)]
                spell = item(g, "Star-Crossed", p, targets)
                spell["refs"] = {cid: g.card(cid)["incarnation"] for cid in targets}
                g.return_card(targets[missing], "trash")
                resolve(g, spell)
                while g.events:
                    g._event(g.events.pop(0))
                self.assertEqual(g.card(targets[missing])["zone"], "trash")
                self.assertEqual(g.card(targets[1 - missing])["zone"], "hand")

    def test_faq_fervent_awaken_only_when_exhausted(self):
        """FAQ Irelia Fervent; CR315.1.b/416.1.c: ready state must change."""
        for exhausted in (False, True):
            with self.subTest(exhausted=exhausted):
                g = fresh()
                cid = add(g, "Irelia, Fervent", 0, exhausted=exhausted)
                g.pending.clear()
                g._start_stage = 0
                g._advance_start()
                count = sum(t["name"] == "fervent" for t in g.pending)
                self.assertEqual(count, int(exhausted))

    def test_hidden_edge_rechecks_original_field(self):
        """CR811.1.d.3/359.3.e.2: Hidden's location restriction persists at resolution."""
        g = fresh()
        target = add(g, "Scuttle Crab", 0, "field0")
        edge = add(g, "Edge of Night", 0, "base")  # normal cleanup already recalled gear
        trigger = g._item("edge_hidden", 0, edge, [target], data={"field": 0})
        trigger["refs"] = {target: g.card(target)["incarnation"]}
        g.move([target], "base", 0)
        resolve(g, trigger)
        while g.events:
            g._event(g.events.pop(0))
        self.assertIsNone(g.card(edge)["attached_to"])


class TargetMatrix(unittest.TestCase):
    def test_all_unit_target_classes_in_both_seats(self):
        """CR355.9/757/758. Explicit expected owner classes across all seven units."""
        policies = {"Battle Preparations": "any", "Discipline": "any", "Defiant Dance": "any",
                    "Charm": "enemy", "Hunker Down": "own", "Twilight Shroud": "own",
                    "Ride the Wind": "own", "Flash": "own", "Star-Crossed": "own"}
        for p, spell_name, unit, owner, zone, protected in itertools.product(
                (0, 1), policies, UNITS, (0, 1), ("base", "field0", "field1"), (False, True)):
            with self.subTest(player=p, spell=spell_name, unit=unit, owner=owner, zone=zone, protected=protected):
                g = fresh()
                cid = add(g, unit, owner, zone)
                g.card(cid)["untargetable"] = protected
                candidates = g._card_targets(item(g, spell_name, p))
                policy = policies[spell_name]
                expected = (policy == "any" or (owner == p if policy == "own" else owner != p)) and not (protected and owner != p)
                self.assertEqual(cid in candidates, expected)

    def test_counter_matrix_all_thirteen_spells_and_both_seats(self):
        """Printed Defy bounds and explicit NSF targeting condition; CR426/355.9."""
        for p, counter, target_name, enemy, chooses_friendly in itertools.product(
                (0, 1), ("Defy", "Abandon", "Not So Fast"), SPELLS, (False, True), (False, True)):
            with self.subTest(p=p, counter=counter, target=target_name, enemy=enemy, chooses=chooses_friendly):
                g = fresh()
                cid = add(g, "Scuttle Crab", p)
                target = item(g, target_name, 1 - p if enemy else p, [cid] if chooses_friendly else [])
                g.stack.append(target)
                candidates = g._counter_targets(item(g, counter, p))
                expected = enemy and chooses_friendly if counter == "Not So Fast" else True
                self.assertEqual(target in candidates, expected)

    def test_all_equipment_unit_pairs_attach_across_locations(self):
        """CR equip/attachment; all 3 equipment x 7 units x both seats x 3 locations."""
        for p, equipment, unit, location in itertools.product((0, 1), EQUIPMENT, UNITS, ("base", "field0", "field1")):
            with self.subTest(p=p, equipment=equipment, unit=unit, location=location):
                g = fresh()
                cid, gear = add(g, unit, p, location), add(g, equipment, p, "base")
                before = g.might(cid)
                g.card(cid)["immobile"] = True
                g.attach(gear, cid)
                self.assertEqual(g.card(gear)["attached_to"], cid)
                self.assertEqual(g.card(gear)["zone"], location)
                self.assertEqual(g.might(cid), before + (1 if equipment == "Guardian Angel" else 2))


class ObservationConformance(unittest.TestCase):
    def test_hidden_sampling_never_assigns_a_card_without_hidden(self):
        """CR811: observed face-down slots constrain the possible hidden identities."""
        g = fresh()
        for field, name in enumerate(("Edge of Night", "Tideturner")):
            cid = add(g, name, 1, f"hidden{field}")
            g.card(cid)["hidden_turn"] = 0
        before = g.encode(0)
        for seed in range(80):
            with self.subTest(seed=seed):
                h = g.clone()
                h.determinize(0, seed)
                np.testing.assert_array_equal(before, h.encode(0))
                for cid, card in h.cards.items():
                    if card["zone"].startswith("hidden"):
                        self.assertIn("[Hidden]", h.defn(cid)["effectiveText"])

    def test_peeked_hidden_identity_is_remembered_after_permission_ends(self):
        """Scuttle grants a look; ending permission doesn't erase learned identity."""
        g = fresh()
        cid = add(g, "Tideturner", 1, "hidden0")
        g.reveal_hidden(1, 0)
        self.assertIn(0, g.card(cid)["known_to"])
        g.turn += 1
        h = g.clone()
        h.determinize(0, 9)
        self.assertEqual(h.card(cid)["id"], NAMES["Tideturner"])

    def test_hiding_does_not_reveal_which_previously_shown_hand_card_was_used(self):
        """CR129.4/811: choosing secretly from a hand must not expose card keys."""
        from riftbound_zero.server import GameRecord, observation
        g = fresh()
        cid = add(g, "Edge of Night", 1, "hand")
        add(g, "Tideturner", 1, "hand")
        g.reveal_hand(1, 0)
        g._event({"kind": "hide", "id": cid, "field": 0})
        public = observation(GameRecord(g, 0, 1))
        hidden = next(c for c in public["players"][1]["cards"] if c["zone"] == "hidden0")
        self.assertIsNone(hidden["id"])
        self.assertNotEqual(hidden["key"], cid)
    def test_unknown_opponent_hand_has_no_physical_slot_oracle(self):
        """CR private/secret information: an unseen draw cannot identify a physical card."""
        g = fresh()
        a, b = g.hand(1)[0], g.deck[1][0]
        h = g.clone()
        h.card(a)["zone"], h.card(b)["zone"] = "deck", "hand"
        h.deck[1][0] = a
        np.testing.assert_array_equal(g.encode(0), h.encode(0))
        self.assertEqual(g.observation_key(0), h.observation_key(0))

    def test_unknown_hidden_card_has_no_physical_slot_oracle(self):
        """CR129.4/811: hidden presence and age are public, identity is private."""
        g = fresh()
        a, b = g.hand(1)[:2]
        g.card(a).update(zone="hidden0", hidden_turn=0)
        h = g.clone()
        h.card(a).update(zone="hand", hidden_turn=-1)
        h.card(b).update(zone="hidden0", hidden_turn=0)
        np.testing.assert_array_equal(g.encode(0), h.encode(0))


class TurnAndTimingConformance(unittest.TestCase):
    def test_ordinary_burnout_finishes_spell_before_victory_cleanup(self):
        """CR321/323.1/432.2: first Burn Out doesn't interrupt remaining instructions."""
        g = fresh()
        clean_board(g)
        for cid in list(g.deck[0]):
            g.card(cid)["zone"] = "banish"
        g.deck[0].clear()
        recover = add(g, "Discipline", 0, "trash")
        source = add(g, "Find Your Center", 0, "chain")
        g.scores[1] = 7
        before = len(g.runes[0])
        spell = g._item("Find Your Center", 0, source, kind="spell")
        g._resolve_item(spell)
        g._advance()
        self.assertEqual(g.card(recover)["zone"], "hand")
        self.assertEqual(len(g.runes[0]), before + 1)
        self.assertEqual(g.card(source)["zone"], "trash")
        self.assertTrue(g.over)
        self.assertIsNone(g.decision)

    def test_scoring_threshold_is_adjudicated_at_cleanup(self):
        """CR323.1/474: crossing eight isn't itself an immediate win instruction."""
        g = fresh()
        clean_board(g)
        g.scores[0] = 7
        g._score(0, 0, "hold")
        self.assertFalse(g.over)
        g._score(0, 1, "hold")
        self.assertEqual(g.scores[0], 9)
        g._cleanup()
        self.assertEqual(g.result(), [1, 0])
    def test_mulligan_and_first_channel_follow_either_first_seat(self):
        """CR117/118/487.7: turn-order mulligans; second player channels three first."""
        for first in (0, 1):
            with self.subTest(first=first):
                g = Game(3, {"first_player": first, "battlefields": ["Sunken Temple", "Targon's Peak"], "record_trace": False})
                self.assertEqual(g.to_move, first)
                g.step(16)
                self.assertEqual(g.to_move, 1 - first)
                g.step(16)
                self.assertEqual(len(g.runes[first]), 2)
                g.step(1)
                self.assertEqual(len(g.runes[1 - first]), 3)
    def test_peak_conquer_after_ending_step_does_not_create_delayed_trigger(self):
        """CR359.3.e.16 explicitly names a late Targon's Peak conquer."""
        g = fresh()
        g._end_event_fired = True
        resolve(g, g._item("peak", 0))
        self.assertEqual(g._peak[0], 0)
    def test_all_holds_complete_before_hold_trigger_priority(self):
        """CR315.2.b/334.1: hold all controlled fields as the outstanding task."""
        g = fresh()
        clean_board(g)
        for field in (0, 1):
            add(g, "Scuttle Crab", 0, f"field{field}")
            add(g, "The Good Stuff", 0, f"field{field}")
            g.controller[field] = 0
        g.phase, g._start_stage = "start", 1
        g._advance()
        self.assertEqual(g.scores[0], 2)
        self.assertEqual(g.scored[0], {"field0", "field1"})

    def test_departed_contester_is_replaced_before_showdown(self):
        """CR323.7.a/323.10.a: staged contested status requires its applicant's unit."""
        g = fresh()
        clean_board(g)
        a, b = add(g, "Scuttle Crab", 0), add(g, "Scuttle Crab", 1)
        g.move([a], "field0", 0)
        g.move([b], "field0", 1)
        g.move([a], "base", 0)
        g._cleanup()
        self.assertEqual(g.staged.get(0), 1)

    def test_noncombat_showdown_precedes_other_staged_combat(self):
        """CR323.11/323.12: noncombat showdowns are handled before staged combats."""
        g = fresh()
        clean_board(g)
        add(g, "Scuttle Crab", 0, "field0")
        add(g, "Scuttle Crab", 1, "field0")
        add(g, "Tideturner", 0, "field1")
        g.staged = {0: 0, 1: 0}
        g._advance()
        self.assertEqual(g.showdown, 1)

    def test_resource_ability_breaks_consecutive_focus_passes(self):
        """CR348/430.2: resource abilities retain focus but are activated abilities."""
        g = fresh()
        clean_board(g)
        add(g, "Scuttle Crab", 0, "field0")
        g.staged = {0: 0}
        g._advance()
        g.step(PASS)
        self.assertEqual(g.to_move, 1)
        g.runes[1] = [{"domain": "calm", "exhausted": False}]
        g.decision = None
        g._ask_window(1)
        g.step(460)
        g.step(PASS)
        self.assertEqual(g.mode, "showdown")
        self.assertEqual(g.to_move, 0)

    def test_resource_ability_breaks_consecutive_priority_passes(self):
        """CR339/430.2: an intervening Add activation isn't another priority pass."""
        g = fresh()
        clean_board(g)
        spell = item(g, "Find Your Center", 0)
        g._finalize_item(spell)
        g._advance()
        g.step(PASS)
        g.runes[1] = [{"domain": "calm", "exhausted": False}]
        g.decision = None
        g._ask_window(1, priority=True)
        g.step(460)
        g.step(PASS)
        self.assertIn(spell, g.stack)
        self.assertEqual(g.to_move, 0)

    def test_timing_matrix_every_main_and_sideboard_card(self):
        """CR144/155/159/806/811/813: normal, showdown and closed windows."""
        reactions = {"Battle Preparations", "Defiant Dance", "Defy", "Discipline", "Flash", "Hunker Down", "Abandon", "Not So Fast", "Star-Crossed"}
        actions = {"Find Your Center", "Ride the Wind"}
        for p, name, mode, priority, own_turn in itertools.product((0, 1), (*SPELLS, *UNITS, *EQUIPMENT, "The Good Stuff"), ("neutral", "showdown"), (False, True), (False, True)):
            with self.subTest(p=p, card=name, mode=mode, priority=priority, own_turn=own_turn):
                g = fresh()
                g.current_turn_player = p if own_turn else 1 - p
                g.mode = mode
                cid = add(g, name, p, "hand")
                expected = name in reactions if priority else name in reactions | actions if mode == "showdown" else own_turn
                self.assertEqual(g._timing(cid, p, priority=priority), expected)

    def test_hidden_permission_is_a_later_turn_reaction_for_each_hidden_card(self):
        """CR811.1.b/d/811.6: eligibility waits until a later turn."""
        for p, name in itertools.product((0, 1), ("Edge of Night", "Evelynn, Entrancing", "Tideturner")):
            with self.subTest(p=p, name=name):
                g = fresh()
                cid = add(g, name, p, "hidden0")
                g.card(cid)["hidden_turn"] = g.turn
                g._ask_window(p, priority=True)
                self.assertFalse(any(v.get("id") == cid for _, _, v in g.decision["options"]))
                g.card(cid)["hidden_turn"] -= 1
                g._ask_window(p, priority=True)
                self.assertTrue(any(v.get("id") == cid for _, _, v in g.decision["options"]))

    def test_ganking_and_group_move_may_use_different_origins(self):
        """CR144.3.b/810: different origins are allowed, each unit needs a legal move."""
        g = fresh()
        a, b, c = add(g, "Scuttle Crab", 0, "base"), add(g, "Tideturner", 0, "field0"), add(g, "Vex, Apathetic", 0, "field0")
        boots = add(g, "Boots of Swiftness", 0)
        g.attach(boots, b)
        g._move_group_prompt(0, "field1", [a])
        candidates = [v for _, _, v in g.decision["options"]]
        self.assertIn(b, candidates)
        self.assertNotIn(c, candidates)


class RuneAndCostConformance(unittest.TestCase):
    def test_explicit_power_can_recycle_ready_or_exhausted_rune(self):
        """CR163/430: different remaining resource states must remain legal options."""
        g = fresh()
        g.runes[0] = [{"domain": "calm", "exhausted": False}, {"domain": "calm", "exhausted": True}]
        g._ask_window(0)
        self.assertIn(480, g.legal())
        self.assertIn(481, g.legal())

    def test_costs_keep_choices_between_runes_referenced_on_the_chain(self):
        """CR356/430.3: pending rune targets make same-color payment choices distinct."""
        g = fresh()
        clean_board(g)
        g.runes[0] = [{"domain": "calm", "exhausted": False} for _ in range(2)]
        g.pools[0] = {"energy": 0, "calm": 0, "chaos": 0}
        g.stack.append(g._item("peak_end", 0, data={"rune_targets": [{"player": 0, "rune": g.runes[0][0]}]}))
        g._ask_payment(0, 1, {}, 0, [])
        self.assertIsNotNone(g.decision)
        self.assertIn(460, g.legal())
        self.assertIn(461, g.legal())
    def test_battle_preparations_may_ready_runes_used_to_pay_for_it(self):
        """CR355/356/416: rune choices precede cost payment; readiness isn't a restriction."""
        g = fresh()
        target = add(g, "Scuttle Crab")
        gear, spell = add(g, "Boots of Swiftness", zone="hand"), add(g, "Battle Preparations", zone="hand")
        g.pools[0] = {"energy": 0, "calm": 0, "chaos": 0}
        g.runes[0] = [{"domain": "calm", "exhausted": False} for _ in range(2)]
        cast(g, spell, [target], showoff=gear, runes=[(0, 0), (0, 1)])
        self.assertTrue(all(r["exhausted"] for r in g.runes[0]))
        settle(g)
        self.assertTrue(all(not r["exhausted"] for r in g.runes[0]))

    def test_selected_rune_departure_does_not_retarget_identical_replacement(self):
        """CR359.3.e.4: a recycled/rechanneled rune is a new game object."""
        g = fresh()
        clean_board(g)
        old = {"domain": "calm", "exhausted": True}
        other = {"domain": "chaos", "exhausted": True}
        g.runes = [[old], [other]]
        trigger = g._item("peak_end", 0, data={"rune_targets": [{"player": 0, "rune": old}, {"player": 1, "rune": other}]})
        replacement = {"domain": "calm", "exhausted": True}
        g.runes[0] = [replacement]
        resolve(g, trigger)
        while g.events:
            g._event(g.events.pop(0))
        self.assertTrue(replacement["exhausted"])
        self.assertFalse(other["exhausted"])

    def test_selected_rune_references_clone_independently(self):
        """Search clone must preserve target-to-board aliasing without sharing mutable state."""
        g = fresh()
        clean_board(g)
        g.runes[0] = [{"domain": "calm", "exhausted": True}]
        trigger = g._item("peak_end", 0, data={"rune_targets": [{"player": 0, "rune": g.runes[0][0]}]})
        g.stack.append(trigger)
        h = g.clone()
        resolve(h, h.stack[-1])
        while h.events:
            h._event(h.events.pop(0))
        self.assertFalse(h.runes[0][0]["exhausted"])
        self.assertTrue(g.runes[0][0]["exhausted"])

    def test_deflect_tax_applies_per_enemy_chosen_unit(self):
        """CR809: enemy Irelia and Vex each impose their own one-power tax."""
        for p, target_name in itertools.product((0, 1), ("Irelia, Fervent", "Vex, Apathetic")):
            with self.subTest(p=p, target=target_name):
                g = fresh()
                target = add(g, target_name, 1 - p)
                spell = item(g, "Discipline", p, [target])
                self.assertEqual((g._cost(spell)[0], sum(g._cost(spell)[1].values()), g._cost(spell)[2]), (2, 0, 1))
                friend = add(g, target_name, p)
                spell["targets"] = [friend]
                self.assertEqual((g._cost(spell)[0], sum(g._cost(spell)[1].values()), g._cost(spell)[2]), (2, 0, 0))
        g = fresh()
        a, b = add(g, "Irelia, Fervent", 1), add(g, "Vex, Apathetic", 1)
        self.assertEqual(g._cost(item(g, "Defiant Dance", 0, [a, b]))[2], 3)

    def test_find_center_discount_threshold_and_flow_base_cost(self):
        """Printed Find Your Center and CR206/829: reduction doesn't change printed cost."""
        for score in range(8):
            with self.subTest(score=score):
                g = fresh()
                g.scores[1] = score
                spell = item(g, "Find Your Center")
                self.assertEqual(g._cost(spell)[0], 1 if score >= 5 else 3)
                self.assertEqual(spell["base_energy"], 3)
        g = fresh()
        spell = item(g, "Twilight Shroud")
        spell["flow"] = True
        self.assertEqual(g._cost(spell), (2, {}, 0))


class CombatConformance(unittest.TestCase):
    def test_each_unit_gear_combination_contributes_printed_might(self):
        """CR137/143.2/467 plus Orianna restriction; all unit/equipment pairs."""
        for name, gear_name, stunned in itertools.product(UNITS, (*EQUIPMENT, "The Good Stuff", None), (False, True)):
            with self.subTest(unit=name, gear=gear_name, stunned=stunned):
                g = fresh()
                cid = add(g, name, 0, "field0")
                g.card(cid)["stun"] = stunned
                if gear_name:
                    gear = add(g, gear_name, 0, "field0")
                    if gear_name in EQUIPMENT:
                        g.attach(gear, cid)
                value = combat_power([{"might": g.might(cid), "stunned": stunned, "orianna": name == "Orianna, Exquisite", "friendly_gear_here": bool(g.gear(0, "field0"))}])
                expected = 0 if stunned or (name == "Orianna, Exquisite" and gear_name is None) else g.might(cid)
                self.assertEqual(value, expected)

    def test_guardian_angel_protects_each_unit_without_deathknell(self):
        """Printed GA; CR367/456/808: replacement prevents death and keeps modifiers."""
        for p, name in itertools.product((0, 1), UNITS):
            with self.subTest(p=p, unit=name):
                g = fresh()
                cid, gear = add(g, name, p, "field0"), add(g, "Guardian Angel", p)
                g.attach(gear, cid)
                g.card(cid).update(buff=True, temp=2, immobile=True, stun=True)
                g.card(cid)["damage"] = g.might(cid) + 1
                g.kill(cid)
                self.assertEqual(g.card(gear)["zone"], "trash")
                self.assertEqual(g.card(cid)["zone"], "base")
                self.assertEqual(g.card(cid)["damage"], 0)
                self.assertTrue(g.card(cid)["exhausted"])
                self.assertTrue(g.card(cid)["buff"])
                self.assertEqual(g.card(cid)["temp"], 2)
                self.assertFalse(any(t["name"] == "scuttle_death" for t in g.pending))

    def test_multiple_angels_consume_only_the_selected_replacement(self):
        """CR372: controller orders replacements; healing prevents another death event."""
        g = fresh()
        cid = add(g, "Scuttle Crab", zone="field0")
        angels = [add(g, "Guardian Angel") for _ in range(2)]
        for gear in angels:
            g.attach(gear, cid)
        g.kill(cid)
        self.assertEqual(g.decision["kind"], "guardian")
        choose_payload(g, angels[1])
        self.assertEqual(g.card(angels[1])["zone"], "trash")
        self.assertEqual(g.card(angels[0])["attached_to"], cid)
        self.assertEqual(g.card(angels[0])["zone"], "base")

    def test_simultaneous_lethal_death_triggers_follow_turn_player_order(self):
        """CR323.4/383.3.d.1/808: simultaneous cleanup deaths use APNAP."""
        for turn in (0, 1):
            with self.subTest(turn=turn):
                g = fresh()
                clean_board(g)
                g.current_turn_player = turn
                a, b = add(g, "Scuttle Crab", 0), add(g, "Scuttle Crab", 1)
                g.card(a)["damage"] = g.card(b)["damage"] = 1
                g._advance()
                self.assertEqual([t["controller"] for t in g.stack if t["name"] == "scuttle_death"], [turn, 1 - turn])

    def test_zero_and_negative_might_need_nonzero_lethal_damage(self):
        """CR142.4/143.2.c: zero damage never kills, including negative Might."""
        for might in (-4, -1, 0):
            with self.subTest(might=might):
                g = fresh()
                cid = add(g, "Scuttle Crab")
                g.card(cid)["temp"] = might
                g._cleanup()
                self.assertTrue(g.is_board(cid))
                self.assertEqual(combat_power([{"might": might}]), 0)
                g.card(cid)["damage"] = 1
                g._cleanup()
                self.assertEqual(g.card(cid)["zone"], "trash")


class CardEffectConformance(unittest.TestCase):
    def test_every_simple_might_spell_affects_each_legal_unit(self):
        """Printed effects; CR158/359: modifiers apply independently of targeting triggers."""
        amounts = {"Battle Preparations": 2, "Discipline": 2, "Twilight Shroud": 1}
        for spell_name, name, p in itertools.product(amounts, UNITS, (0, 1)):
            with self.subTest(spell=spell_name, unit=name, p=p):
                g = fresh()
                cid = add(g, name, p)
                spell = item(g, spell_name, p, [cid])
                before, hand = g.might(cid), len(g.hand(p))
                resolve(g, spell)
                while g.events:
                    g._event(g.events.pop(0))
                self.assertEqual(g.might(cid), before + amounts[spell_name])
                if spell_name == "Discipline":
                    self.assertEqual(len(g.hand(p)), hand + 1)
                if spell_name == "Twilight Shroud":
                    self.assertFalse(g.can_target(1 - p, cid))
                    self.assertTrue(g.can_target(p, cid))

    def test_defiant_dance_keeps_distinct_independent_targets(self):
        """Printed Dance; CR355/359: another unit is distinct; either half may mistarget."""
        for p, invalid in itertools.product((0, 1), (None, 0, 1)):
            with self.subTest(p=p, invalid=invalid):
                g = fresh()
                targets = [add(g, "Scuttle Crab", p), add(g, "Vex, Apathetic", 1 - p)]
                spell = item(g, "Defiant Dance", p, targets)
                spell["refs"] = {cid: g.card(cid)["incarnation"] for cid in targets}
                self.assertNotIn(targets[0], g._card_targets({**spell, "targets": [targets[0]]}))
                if invalid is not None:
                    g.return_card(targets[invalid], "hand")
                resolve(g, spell)
                while g.events:
                    g._event(g.events.pop(0))
                for index, delta in enumerate((2, -2)):
                    self.assertEqual(g.card(targets[index])["temp"], 0 if invalid == index else delta)

    def test_protection_gained_after_targeting_mistargets_only_enemy_effect(self):
        """CR359.3.e.2/757/758: target protection is checked on resolution."""
        for p, friendly in itertools.product((0, 1), (False, True)):
            with self.subTest(p=p, friendly=friendly):
                g = fresh()
                cid = add(g, "Scuttle Crab", p if friendly else 1 - p)
                spell = item(g, "Discipline", p, [cid])
                spell["refs"] = {cid: g.card(cid)["incarnation"]}
                g.card(cid)["untargetable"] = True
                before = len(g.hand(p))
                resolve(g, spell)
                while g.events:
                    g._event(g.events.pop(0))
                self.assertEqual(g.card(cid)["temp"], 2 if friendly else 0)
                self.assertEqual(len(g.hand(p)), before + 1)

    def test_hunker_and_ride_apply_to_each_unit_with_negated_moves(self):
        """Printed Hunker/Ride; CR359.3.e.14.b: a negated move may still ready."""
        for p, name, spell_name in itertools.product((0, 1), UNITS, ("Hunker Down", "Ride the Wind")):
            with self.subTest(p=p, unit=name, spell=spell_name):
                g = fresh()
                cid = add(g, name, p, "base", exhausted=True)
                g.card(cid)["immobile"] = True
                spell = item(g, spell_name, p, [cid], destination="field0")
                before = len(g.hand(p))
                self.assertIn(cid, g._card_targets({**spell, "targets": []}))
                resolve(g, spell)
                while g.events:
                    g._event(g.events.pop(0))
                self.assertEqual(g.card(cid)["zone"], "base")
                self.assertFalse(g.card(cid)["exhausted"])
                self.assertEqual(len(g.hand(p)), before + (1 if spell_name == "Hunker Down" else 0))

    def test_find_center_channels_at_most_remaining_runes_exhausted(self):
        """Printed FYC; CR431.3: draw still occurs with an empty rune deck."""
        for remaining in (0, 1, 2):
            with self.subTest(remaining=remaining):
                g = fresh()
                g.rune_deck[0] = ["calm"] * remaining
                spell = item(g, "Find Your Center")
                hand, board = len(g.hand(0)), len(g.runes[0])
                resolve(g, spell)
                while g.events:
                    g._event(g.events.pop(0))
                self.assertEqual(len(g.hand(0)), hand + 1)
                self.assertEqual(len(g.runes[0]), board + min(1, remaining))
                if remaining:
                    self.assertTrue(g.runes[0][-1]["exhausted"])

    def test_scuttle_play_and_death_effects_are_separate(self):
        """Printed Scuttle; CR383.4.a/808: play draws; death reveals and grants XP."""
        for p in (0, 1):
            with self.subTest(p=p):
                g = fresh()
                crab = add(g, "Scuttle Crab", p)
                before = len(g.hand(p))
                resolve(g, g._item("scuttle_play", p, crab))
                while g.events:
                    g._event(g.events.pop(0))
                self.assertEqual(len(g.hand(p)), before + 1)
                self.assertEqual(g.xp[p], 0)
                resolve(g, g._item("scuttle_death", p, crab))
                self.assertEqual(g.xp[p], 1)
                self.assertTrue(all(p in g.card(cid)["known_to"] for cid in g.hand(1 - p)))

    def test_evelynn_hidden_pull_uses_actor_not_unit_owner(self):
        """Printed Evelynn + FAQ Vex: stunned source can pull an enemy unit."""
        for p in (0, 1):
            with self.subTest(p=p):
                g = fresh()
                eve, target = add(g, "Evelynn, Entrancing", p, "field0"), add(g, "Tideturner", 1 - p, "base")
                g.card(eve)["stun"] = True
                g.card(target)["move_blocked_by"].add(1 - p)
                trigger = g._item("evelynn_hidden", p, eve, [target])
                resolve(g, trigger)
                while g.events:
                    g._event(g.events.pop(0))
                self.assertEqual(g.card(target)["zone"], "field0")

    def test_tideturner_each_move_can_be_negated_independently(self):
        """FAQ Vex/CR359.3.e.14.b: first negation does not negate the second move."""
        for blocked in (0, 1):
            with self.subTest(blocked=blocked):
                g = fresh()
                tide, target = add(g, "Tideturner", 0, "base"), add(g, "Scuttle Crab", 0, "field0")
                g.card((tide, target)[blocked])["immobile"] = True
                resolve(g, g._item("tideturner", 0, tide, [target]))
                while g.events:
                    g._event(g.events.pop(0))
                self.assertEqual(g.card(tide)["zone"], "base" if blocked == 0 else "field0")
                self.assertEqual(g.card(target)["zone"], "base" if blocked == 0 else "field0")

    def test_adaptatron_can_kill_any_of_the_four_gears_then_buff_once(self):
        """Printed Adaptatron: gear has no ownership restriction; buff cannot stack."""
        for p, gear_name, owner, buffed in itertools.product((0, 1), (*EQUIPMENT, "The Good Stuff"), (0, 1), (False, True)):
            with self.subTest(p=p, gear=gear_name, owner=owner, buffed=buffed):
                g = fresh()
                source, target = add(g, "Adaptatron", p, "field0"), add(g, gear_name, owner)
                g.card(source)["buff"] = buffed
                resolve(g, g._item("adaptatron", p, source, [target]))
                while g.events:
                    g._event(g.events.pop(0))
                self.assertEqual(g.card(target)["zone"], "trash")
                self.assertTrue(g.card(source)["buff"])
                self.assertEqual(g.might(source), 4)

    def test_adaptatron_completes_buff_before_lethal_cleanup_after_gear_loss(self):
        """CR158.3/321: cleanup cannot interrupt kill-then-buff resolution."""
        g = fresh()
        source, gear = add(g, "Adaptatron", 0), add(g, "Boots of Swiftness", 0)
        g.attach(gear, source)
        g.card(source)["damage"] = 3
        resolve(g, g._item("adaptatron", 0, source, [gear]))
        g.decision = None
        g._advance()
        self.assertTrue(g.is_board(source))
        self.assertEqual(g.might(source), 4)

    def test_not_so_fast_counters_one_item_and_ignores_nontargeting_vex(self):
        """FAQ Karthus/CR359.3.e.9.a: separate items; board-to-board relocation counts."""
        g = fresh()
        carrier = add(g, "Scuttle Crab", 0, "field0")
        target = add(g, "Boots of Swiftness", 0)
        g.attach(target, carrier)
        source = add(g, "Adaptatron", 1)
        first = g._item("adaptatron", 1, source, [target])
        second = g._item("adaptatron", 1, source, [target])
        vex = g._item("vex_play", 1, source, data={"unit": target, "incarnation": 0})
        g.stack = [first, second, vex]
        counter = item(g, "Not So Fast", 0)
        self.assertEqual(g._counter_targets(counter), [first, second])
        g.move([carrier], "base", 0)
        self.assertEqual(g._counter_targets(counter), [first, second])
        g.counter(first["serial"])
        self.assertIn(second, g.stack)
        g.return_card(target, "hand")
        self.assertEqual(g._counter_targets(counter), [])

    def test_sunken_temple_triggers_once_per_mighty_conquest_and_keeps_snapshot(self):
        """FAQ Temple/CR473.2: Mighty is checked on conquer, before end-combat cleanup."""
        for p, name in itertools.product((0, 1), UNITS):
            with self.subTest(p=p, unit=name):
                g = fresh()
                cid = add(g, name, p, "field0")
                g.card(cid)["temp"] = 5 - g.might(cid)
                g._score(p, 0, "conquer")
                temples = [t for t in g.pending if t["name"] == "temple"]
                self.assertEqual(len(temples), 1)
                g.card(cid)["temp"] -= 1
                self.assertIn(temples[0], g.pending)
                g._score(p, 0, "conquer")
                self.assertEqual(sum(t["name"] == "temple" for t in g.pending), 1)

    def test_already_scored_field_does_not_generate_good_stuff_hold_triggers(self):
        """CR471/472/473.2: retaining control isn't a second Hold that turn."""
        g = fresh()
        clean_board(g)
        add(g, "Scuttle Crab", 0, "field0")
        add(g, "The Good Stuff", 0, "field0")
        g.controller[0] = 0
        g.scored[0] = {"field0"}
        g.phase, g._start_stage = "start", 1
        g._advance_start()
        self.assertFalse(any(t["name"] in {"good_stuff_hold", "deploy_kill"} for t in g.pending))

if __name__ == "__main__":
    unittest.main()
