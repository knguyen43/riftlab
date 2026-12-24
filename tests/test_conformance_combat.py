"""Full combat outcomes for every pinned unit pair and gear combination."""
import itertools
import unittest

from riftbound_zero.game import PASS, SKIP, YES
from test_game import fresh, cast, choose_payload
from test_conformance import UNITS, EQUIPMENT, add, clean_board


class CombatPairMatrix(unittest.TestCase):
    def test_scuttle_death_window_hidden_evelynn_restarts_combat_after_recall(self):
        """FAQ cleanup timing + CR468.2/468.3.d.1: FEPR can reintroduce an attacker."""
        g = fresh()
        clean_board(g)
        g.current_turn_player = 1
        attacker = add(g, "Irelia, Fervent", 0, "base", exhausted=True)
        orianna = add(g, "Orianna, Exquisite", 1, "field0")
        crab = add(g, "Scuttle Crab", 1, "field0")
        eve = add(g, "Evelynn, Entrancing", 1, "hidden0")
        g.card(eve)["hidden_turn"] = 0
        g.controller[0] = 1
        g.move([attacker], "field0", 0)
        g._advance()
        old_combat = g.combat
        g.step(PASS)
        g.step(PASS)
        choose_payload(g, {"id": crab, "amount": 1})
        choose_payload(g, {"id": orianna, "amount": 3})
        self.assertEqual(g.card(attacker)["zone"], "base")
        self.assertEqual(g.stack[-1]["name"], "scuttle_death")
        self.assertEqual(g.to_move, 1)
        cast(g, eve, hidden=True, destination="field0")
        self.assertEqual(g.decision["kind"], "trigger_target")
        choose_payload(g, attacker)
        for _ in range(20):
            if g.combat is not old_combat:
                break
            if g.decision["kind"] == "payment":
                g.step(g.legal()[0])
                continue
            self.assertEqual(g.decision["kind"], "priority")
            g.step(PASS)
        else:
            self.fail("Expected combat to restart after attacker was pulled back")
        self.assertEqual(g.card(attacker)["zone"], "field0")
        self.assertEqual(g.combat["attacker"], 0)
        self.assertEqual(g.combat["defender"], 1)
        self.assertEqual(g.combat["stage"], "showdown")
        self.assertEqual(g.xp[1], 1)

    def test_every_unit_pair_with_each_gear_combination_in_both_seats(self):
        """CR137/142/144/467/468; Orianna, Backline, Guardian Angel and Deploy."""
        gear_types = (None, *EQUIPMENT, "The Good Stuff")
        base_might = {"Irelia, Fervent": 4, "Evelynn, Entrancing": 2, "Orianna, Exquisite": 4,
                      "Scuttle Crab": 0, "Tideturner": 2, "Vex, Apathetic": 4, "Adaptatron": 3}
        bonus = {None: 0, "Boots of Swiftness": 2, "Edge of Night": 2, "Guardian Angel": 1, "The Good Stuff": 0}
        for p, attacker_name, defender_name, a_gear, d_gear in itertools.product((0, 1), UNITS, UNITS, gear_types, gear_types):
            with self.subTest(attacker_seat=p, attacker=attacker_name, defender=defender_name, attack_gear=a_gear, defend_gear=d_gear):
                g = fresh()
                clean_board(g)
                g.current_turn_player = p
                a = add(g, attacker_name, p, "base", exhausted=True)
                d = add(g, defender_name, 1 - p, "field0")
                g.controller[0] = 1 - p
                for unit, owner, name in ((a, p, a_gear), (d, 1 - p, d_gear)):
                    if name:
                        gear = add(g, name, owner, "field0" if name == "The Good Stuff" else "base")
                        if name in EQUIPMENT:
                            g.attach(gear, unit)
                attack_might = base_might[attacker_name] + bonus[a_gear]
                defend_might = base_might[defender_name] + bonus[d_gear] + int(defender_name == "Orianna, Exquisite")
                attack_damage = 0 if attacker_name == "Orianna, Exquisite" and a_gear is None else attack_might
                defend_damage = 0 if defender_name == "Orianna, Exquisite" and d_gear is None else defend_might
                a_lethal = defend_damage > 0 and defend_damage >= attack_might
                d_lethal = attack_damage > 0 and attack_damage >= defend_might
                expected_d = "base" if d_lethal and d_gear == "Guardian Angel" else "trash" if d_lethal else "field0"
                expected_a = "base" if a_lethal and a_gear == "Guardian Angel" else "trash" if a_lethal else "base" if expected_d == "field0" else "field0"
                g.move([a], "field0", p)
                g._advance()
                for _ in range(160):
                    if g.mode == "neutral" and g.showdown is None and not g.stack and not g.pending:
                        break
                    decision = g.decision
                    kind = decision["kind"]
                    if kind in {"window", "priority"}:
                        g.step(PASS)
                    elif kind in {"optional_cost", "legend_choose", "trigger_target"}:
                        g.step(SKIP)
                    elif kind == "rune_target":
                        g.step(YES)
                    else:
                        g.step(g.legal()[0])
                else:
                    self.fail("Combat fixture failed to finish")
                self.assertEqual(g.card(a)["zone"], expected_a)
                self.assertEqual(g.card(d)["zone"], expected_d)
                self.assertEqual(g.scores[p], int(expected_a == "field0"))
                self.assertEqual(g.scores[1 - p], 0)
                for cid in g.units():
                    self.assertEqual(g.card(cid)["damage"], 0)

