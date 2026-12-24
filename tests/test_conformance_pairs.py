"""Remaining named-card pairs and lifecycle boundaries for the pinned mirror."""
import itertools
import unittest

from riftbound_zero.game import NAMES, YES, SKIP, PASS
from riftbound_zero.effects import resolve
from test_game import fresh, cast, settle, choose_payload
from test_conformance import UNITS, EQUIPMENT, SPELLS, add, item, clean_board


def execute_events(g):
    previous_decision = g.decision
    for _ in range(100):
        if not g.events:
            return
        g._event(g.events.pop(0))
        if g.decision and g.decision is not previous_decision:
            return
    raise AssertionError("Instruction fixture did not finish")


class NamedPairsConformance(unittest.TestCase):
    def test_temple_optional_payment_draws_and_decline_does_not(self):
        """Printed Temple/CR383.3.b: optional base cost is paid before ability resolves."""
        for p, pay in itertools.product((0, 1), (False, True)):
            with self.subTest(p=p, pay=pay):
                g = fresh()
                clean_board(g)
                before, energy = len(g.hand(p)), g.pools[p]["energy"]
                g._prepare_trigger(g._item("temple", p))
                choose_payload(g, pay)
                settle(g)
                self.assertEqual(len(g.hand(p)), before + int(pay))
                self.assertEqual(g.pools[p]["energy"], energy - int(pay))

    def test_predict_keep_recycle_and_empty_deck(self):
        """Printed Abandon/CR417/432.1.c: looking at empty deck doesn't Burn Out."""
        for p, recycle in itertools.product((0, 1), (False, True)):
            with self.subTest(p=p, recycle=recycle):
                g = fresh()
                top, size = g.deck[p][0], len(g.deck[p])
                g.predict(p)
                choose_payload(g, recycle)
                self.assertEqual(len(g.deck[p]), size)
                self.assertEqual(g.deck[p][-1 if recycle else 0], top)
                self.assertIn(top, g._known_bottom[p] if recycle else g._known_top[p])
        g = fresh()
        g.deck[0].clear()
        g.decision = None
        g.predict(0)
        self.assertIsNone(g.decision)
        self.assertEqual(g.scores, [0, 0])

    def test_current_showdown_becomes_combat_when_second_player_moves_in(self):
        """CR323.13/344.1: a noncombat showdown becomes combat when both sides enter."""
        g = fresh()
        clean_board(g)
        add(g, "Scuttle Crab", 0, "field0")
        unit = add(g, "Tideturner", 1, "base", exhausted=True)
        spell = add(g, "Ride the Wind", 1, "hand")
        g.staged = {0: 0}
        g._advance()
        g.step(PASS)
        cast(g, spell, [unit], destination="field0")
        settle(g)
        self.assertEqual(g.combat["attacker"], 0)
        self.assertEqual(g.combat["defender"], 1)
        self.assertEqual(g.showdown, 0)
        self.assertFalse(g.card(unit)["exhausted"])

    def test_turn_player_can_choose_between_two_noncombat_showdowns(self):
        """CR323.11: turn player chooses the order of same-priority staged showdowns."""
        g = fresh()
        clean_board(g)
        add(g, "Scuttle Crab", 0, "field0")
        add(g, "Tideturner", 1, "field1")
        g.staged = {0: 0, 1: 1}
        g._advance()
        self.assertEqual(g.decision["kind"], "staged_order")
        choose_payload(g, 1)
        self.assertEqual(g.showdown, 1)
        self.assertEqual(g.focus, 1)
    def test_actual_counter_spell_pairs_respect_card_target_schemas(self):
        """Printed 13 spell texts; NSF isn't transitive through another counterspell."""
        unit_any = {"Battle Preparations", "Discipline", "Defiant Dance"}
        own_only = {"Hunker Down", "Ride the Wind", "Twilight Shroud", "Flash"}
        for p, counter_name, target_name, enemy in itertools.product((0, 1), ("Defy", "Abandon", "Not So Fast"), SPELLS, (False, True)):
            if not enemy and counter_name == target_name and counter_name in {"Abandon", "Not So Fast"}:
                continue  # Only one copy of each in the supplied sideboard.
            with self.subTest(p=p, counter=counter_name, target=target_name, enemy=enemy):
                g = fresh()
                source_player = 1 - p if enemy else p
                friend = add(g, "Scuttle Crab", p)
                source_unit = add(g, "Tideturner", source_player)
                if target_name in unit_any:
                    targets = [friend] + ([source_unit] if target_name == "Defiant Dance" else [])
                elif target_name in own_only:
                    targets = [source_unit]
                elif target_name == "Charm":
                    targets = [add(g, "Evelynn, Entrancing", 1 - source_player)]
                elif target_name == "Star-Crossed":
                    targets = [source_unit, add(g, "Evelynn, Entrancing", 1 - source_player)]
                else:
                    targets = []
                target = item(g, target_name, source_player, targets)
                g.stack.append(target)
                counter = item(g, counter_name, p)
                expects_friendly = target_name in unit_any | {"Charm", "Star-Crossed"}
                expected = enemy and expects_friendly if counter_name == "Not So Fast" else True
                self.assertEqual(target in g._counter_targets(counter), expected)

    def test_permanents_enter_before_any_response_and_cannot_be_countered(self):
        """CR337.2/359.2.c: units and gear enter on finalization, not spell resolution."""
        for p, name in itertools.product((0, 1), (*UNITS, *EQUIPMENT, "The Good Stuff")):
            with self.subTest(p=p, card=name):
                g = fresh()
                clean_board(g)
                permanent = item(g, name, p, destination="field0" if name == "The Good Stuff" else "base")
                g._finalize_item(permanent)
                self.assertTrue(g.is_board(permanent["source"]))
                self.assertNotIn(permanent, g.stack)
                for counter_name in ("Defy", "Abandon", "Not So Fast"):
                    self.assertNotIn(permanent, g._counter_targets(item(g, counter_name, 1 - p)))

    def test_legend_and_fervent_target_trigger_matrix_all_units_and_both_controllers(self):
        """FAQ Irelia/CR383.4.b: only friendly unit targets trigger Blade Dancer."""
        for p, name, friendly in itertools.product((0, 1), UNITS, (False, True)):
            with self.subTest(p=p, unit=name, friendly=friendly):
                g = fresh()
                clean_board(g)
                cid = add(g, name, p if friendly else 1 - p)
                spell = item(g, "Discipline", p, [cid])
                g._finalize_item(spell)
                self.assertEqual(sum(t["name"] == "legend_ready" for t in g.pending), int(friendly))
                self.assertEqual(sum(t["name"] == "fervent" for t in g.pending), int(friendly and name == "Irelia, Fervent"))

    def test_hunker_global_move_prohibition_applies_to_all_movement_effects(self):
        """Printed Hunker/CR359.3.e.14/448: a unit-level prohibition covers every actor."""
        for effect in ("Charm", "Ride the Wind", "Flash", "evelynn_hidden", "tideturner"):
            with self.subTest(effect=effect):
                g = fresh()
                cid = add(g, "Scuttle Crab", 1 if effect in {"Charm", "evelynn_hidden"} else 0, "base", exhausted=True)
                g.card(cid)["immobile"] = True
                if effect in {"Charm", "Ride the Wind", "Flash"}:
                    spell = item(g, effect, 0, [cid], destination="field0")
                else:
                    source = add(g, "Evelynn, Entrancing" if effect == "evelynn_hidden" else "Tideturner", 0, "field0")
                    spell = g._item(effect, 0, source, [cid])
                resolve(g, spell)
                execute_events(g)
                self.assertEqual(g.card(cid)["zone"], "base")

    def test_ability_base_costs_are_not_the_sources_printed_cost(self):
        """CR206.1: ability base cost is separate from the permanent's printed cost."""
        g = fresh()
        for name, source_name, energy, power in (("equip", "Boots of Swiftness", 0, 1),
                ("fervent", "Irelia, Fervent", 0, 0), ("vex_play", "Vex, Apathetic", 0, 0),
                ("scuttle_play", "Scuttle Crab", 0, 0), ("legend_ready", None, 0, 1),
                ("legend_conquer", None, 1, 0), ("temple", None, 1, 0)):
            with self.subTest(ability=name):
                source = add(g, source_name) if source_name else None
                ability = g._item(name, 0, source)
                self.assertEqual((ability["base_energy"], ability["base_power"]), (energy, power))

    def test_evelynn_target_locations_and_protection(self):
        """Printed Evelynn/CR355.9/757: enemy, different location, source still at a field."""
        for p, source_location, target_location, protected in itertools.product((0, 1), ("base", "field0", "field1"), ("base", "field0", "field1"), (False, True)):
            with self.subTest(p=p, source=source_location, target=target_location, protected=protected):
                g = fresh()
                source, target = add(g, "Evelynn, Entrancing", p, source_location), add(g, "Irelia, Fervent", 1 - p, target_location)
                g.card(target)["untargetable"] = protected
                g._prepare_trigger(g._item("evelynn_hidden", p, source))
                choices = [v for _, _, v in g.decision["options"]]
                self.assertEqual(target in choices, source_location != "base" and source_location != target_location and not protected)

    def test_flash_can_choose_zero_and_abandon_predicts_after_mistarget(self):
        """CR355.13/359.3.e.11: zero is legal; independent instructions still execute."""
        g = fresh()
        source = add(g, "Flash", 0, "hand")
        cast(g, source)
        self.assertEqual(g.stack[-1]["targets"], [])
        settle(g)
        spell = item(g, "Abandon", 0, stack_target=-1)
        resolve(g, spell)
        execute_events(g)
        self.assertEqual(g.decision["kind"], "predict")
    def test_charm_moves_every_enemy_unit_even_when_its_owner_is_blocked(self):
        """FAQ Vex; printed Charm; CR412/448: movement uses the spell controller."""
        for p, name, origin, destination in itertools.product((0, 1), UNITS, ("base", "field0", "field1"), ("base", "field0", "field1")):
            if origin == destination:
                continue
            with self.subTest(p=p, unit=name, origin=origin, destination=destination):
                g = fresh()
                cid = add(g, name, 1 - p, origin, exhausted=True)
                g.card(cid)["move_blocked_by"].add(1 - p)
                resolve(g, item(g, "Charm", p, [cid], destination=destination))
                execute_events(g)
                self.assertEqual(g.card(cid)["zone"], destination)
                self.assertTrue(g.card(cid)["exhausted"])

    def test_flash_moves_two_distinct_units_and_their_equipment_without_readying(self):
        """Printed Flash/CR355.13/448/716; attached gear follows board relocation."""
        for p, name, equipment in itertools.product((0, 1), UNITS, EQUIPMENT):
            with self.subTest(p=p, unit=name, gear=equipment):
                g = fresh()
                first, second = add(g, name, p, "field0", exhausted=True), add(g, "Scuttle Crab", p, "field1")
                gear = add(g, equipment, p)
                g.attach(gear, first)
                spell = item(g, "Flash", p, [first, second])
                resolve(g, spell)
                execute_events(g)
                self.assertEqual([g.card(c)["zone"] for c in (first, second, gear)], ["base"] * 3)
                self.assertTrue(g.card(first)["exhausted"])
                self.assertEqual(g.card(gear)["attached_to"], first)

    def test_ride_wind_successful_move_and_ready_every_unit(self):
        """Printed Ride; CR416/448: effect movement doesn't itself exhaust a unit."""
        for p, name in itertools.product((0, 1), UNITS):
            with self.subTest(p=p, unit=name):
                g = fresh()
                cid = add(g, name, p, "base", exhausted=True)
                resolve(g, item(g, "Ride the Wind", p, [cid], destination="field1"))
                execute_events(g)
                self.assertEqual(g.card(cid)["zone"], "field1")
                self.assertFalse(g.card(cid)["exhausted"])

    def test_all_counter_effect_dispatches_remove_exactly_the_chosen_item(self):
        """Printed Defy/Abandon/NSF, FAQ Abandon; CR426/829."""
        for p, counter_name, flow in itertools.product((0, 1), ("Defy", "Abandon", "Not So Fast"), (False, True)):
            with self.subTest(p=p, counter=counter_name, flow=flow):
                g = fresh()
                friend = add(g, "Scuttle Crab", p)
                target_name = "Twilight Shroud" if flow else "Discipline"
                unit = add(g, "Scuttle Crab", 1 - p) if flow else friend
                target = item(g, target_name, 1 - p, [unit])
                target["flow"] = flow
                g.card(target["source"])["zone"] = "chain"
                unrelated = item(g, "Find Your Center", 1 - p)
                g.stack = [unrelated, target]
                counter = item(g, counter_name, p, stack_target=target["serial"])
                resolve(g, counter)
                execute_events(g)
                self.assertIn(unrelated, g.stack)
                if counter_name == "Not So Fast" and flow:
                    self.assertIn(target, g.stack)  # enemy Shroud chooses its own unit
                    continue
                self.assertNotIn(target, g.stack)
                self.assertEqual(g.card(target["source"])["zone"], "banish" if flow else "hand" if counter_name == "Abandon" else "trash")
                if counter_name == "Abandon":
                    self.assertEqual(g.decision["kind"], "predict")

    def test_vex_play_trigger_matrix_all_units_and_gears(self):
        """FAQ Vex/CR420: only played units trigger Vex; ready gear isn't a unit."""
        for p, name, vex_location in itertools.product((0, 1), (*UNITS, *EQUIPMENT, "The Good Stuff"), ("base", "field0", "field1")):
            with self.subTest(p=p, card=name, vex_location=vex_location):
                g = fresh()
                clean_board(g)
                add(g, "Vex, Apathetic", 1 - p, vex_location)
                permanent = item(g, name, p, destination="base")
                g._resolve_item(permanent)
                self.assertEqual(sum(t["name"] == "vex_play" for t in g.pending), int(name in UNITS and vex_location != "base"))
                self.assertEqual(g.card(permanent["source"])["exhausted"], name in UNITS)

    def test_evelynn_play_effect_only_from_hidden_on_her_controllers_turn(self):
        """Printed Evelynn/CR383.4.a/811: both conditions must hold at play."""
        for p, hidden, own_turn in itertools.product((0, 1), (False, True), (False, True)):
            with self.subTest(p=p, hidden=hidden, own_turn=own_turn):
                g = fresh()
                clean_board(g)
                g.current_turn_player = p if own_turn else 1 - p
                permanent = item(g, "Evelynn, Entrancing", p, hidden=hidden, hidden_field=0, destination="field0")
                g._resolve_item(permanent)
                self.assertEqual(sum(t["name"] == "evelynn_hidden" for t in g.pending), int(hidden and own_turn))

    def test_tideturner_target_matrix_every_other_location_and_unit(self):
        """FAQ errata Tideturner; CR811 exception: own unit at another location."""
        for p, name, source_location, target_location, own in itertools.product((0, 1), UNITS, ("base", "field0", "field1"), ("base", "field0", "field1"), (False, True)):
            with self.subTest(p=p, unit=name, source=source_location, target=target_location, own=own):
                g = fresh()
                tide = add(g, "Tideturner", p, source_location)
                target = add(g, name, p if own else 1 - p, target_location)
                g._prepare_trigger(g._item("tideturner", p, tide))
                candidates = [v for _, _, v in g.decision["options"]]
                self.assertEqual(target in candidates, own and source_location != target_location)

    def test_good_stuff_discard_is_not_a_cost_or_prerequisite_for_draw(self):
        """Printed Good Stuff; CR158/359.3.e.11: draw remains with no card to discard."""
        for p, empty in itertools.product((0, 1), (False, True)):
            with self.subTest(p=p, empty=empty):
                g = fresh()
                source = add(g, "The Good Stuff", p, "field0")
                if empty:
                    for cid in g.hand(p):
                        g.return_card(cid, "banish")
                before = len(g.hand(p))
                resolve(g, g._item("good_stuff_play", p, source))
                if empty:
                    self.assertEqual(before, 0)
                else:
                    self.assertEqual(g.decision["kind"], "discard")
                    self.assertEqual(len(g.hand(p)), before)
                    choose_payload(g, g.hand(p)[0])
                execute_events(g)
                self.assertEqual(len(g.hand(p)), before + (3 if empty else 2))

    def test_deploy_can_choose_either_field_regardless_of_controller(self):
        """FAQ Rakelstake/CR830: Deploy allows any battlefield, never base."""
        for p, controller in itertools.product((0, 1), (None, 0, 1)):
            with self.subTest(p=p, controller=controller):
                g = fresh()
                g.controller = [controller, controller]
                g._cast_targets(item(g, "The Good Stuff", p))
                self.assertEqual({v for _, _, v in g.decision["options"]}, {"field0", "field1"})

    def test_hall_checks_after_outgoing_move_and_after_complete_mistarget(self):
        """FAQ Hall/CR359.3.e.10/420.4: a resolving mistarget still counts as played."""
        for leaves in (False, True):
            with self.subTest(leaves=leaves):
                g = fresh()
                clean_board(g)
                g.fields[0] = NAMES["Abandoned Hall"]
                holder = add(g, "Scuttle Crab", 0, "field0")
                other = add(g, "Tideturner", 0)
                spell = item(g, "Flash" if leaves else "Discipline", 0, [holder if leaves else other])
                spell["refs"] = {cid: g.card(cid)["incarnation"] for cid in spell["targets"]}
                if not leaves:
                    g.return_card(other, "hand")
                g._resolve_item(spell)
                execute_events(g)
                self.assertEqual(any(t["name"] == "hall" for t in g.pending), not leaves)

    def test_legend_conquer_cost_is_optional_even_if_legend_already_ready(self):
        """Printed Blade Dancer/CR383.3: optional cost is chosen at finalization."""
        for p, exhausted in itertools.product((0, 1), (False, True)):
            with self.subTest(p=p, exhausted=exhausted):
                g = fresh()
                clean_board(g)
                g.legends[p]["exhausted"] = exhausted
                g._prepare_trigger(g._item("legend_conquer", p))
                self.assertEqual(g.decision["kind"], "optional_cost")
                self.assertEqual(set(g.legal()), {YES, SKIP})
                choose_payload(g, True)
                settle(g)
                self.assertFalse(g.legends[p]["exhausted"])

    def test_end_expiration_clears_temporary_effects_but_keeps_buffs_and_gear(self):
        """CR317.2: heal before expiration; modifiers expire for both players."""
        g = fresh()
        for p in (0, 1):
            cid, gear = add(g, "Scuttle Crab", p, "base"), add(g, "Guardian Angel", p)
            g.attach(gear, cid)
            g.card(cid).update(temp=4, damage=3, stun=True, immobile=True, untargetable=True, buff=True, move_blocked_by={p})
            g.pools[p] = {"energy": 3, "calm": 2, "chaos": 2}
        g._finish_turn()
        for cid in g.units():
            c = g.card(cid)
            self.assertEqual((c["damage"], c["temp"], c["stun"], c["immobile"], c["untargetable"], c["move_blocked_by"]), (0, 0, False, False, False, set()))
            self.assertTrue(c["buff"])
            self.assertEqual(len(g.attachments(cid)), 1)
        self.assertTrue(all(not any(pool.values()) for pool in g.pools))


if __name__ == "__main__":
    unittest.main()
