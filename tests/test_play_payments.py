"""Costs asserted through real play/Equip actions, not effect-only fixtures.

Authority: current printed cards; CR356--359, 430.3, 811 and 818.
"""
import itertools
import unittest

from riftbound_zero.game import Game, PLAY, HIDDEN, HIDE, EQUIP
from test_game import fresh, place, choose_payload, settle
from scripts.payment_ledger import PRINTED_COSTS, EQUIP_DOMAIN, LedgerGame


PERMANENTS = ("Irelia, Fervent", "Boots of Swiftness", "Edge of Night", "Evelynn, Entrancing",
              "Guardian Angel", "Orianna, Exquisite", "Scuttle Crab", "The Good Stuff",
              "Tideturner", "Vex, Apathetic", "Adaptatron")
HIDDEN_CARDS = ("Edge of Night", "Evelynn, Entrancing", "Tideturner")


class PlayPaymentConformance(unittest.TestCase):
    def fixture(self, player=0):
        g = fresh()
        g.current_turn_player = g.focus = player
        g.mode, g.phase = "neutral", "main"
        g.pools = [{"energy":20,"calm":10,"chaos":10} for _ in range(2)]
        g._ask_window(player)
        return g

    def test_each_permanent_pays_printed_cost_exactly_once_through_play_actions(self):
        for player, name in itertools.product((0,1), PERMANENTS):
            with self.subTest(player=player,card=name):
                g = self.fixture(player)
                cid = place(g,name,player,"hand",sideboard=name=="Adaptatron")
                g._ask_window(player)
                before = dict(g.pools[player]); other = dict(g.pools[1-player])
                g.step(PLAY+cid%40)
                self.assertEqual(g.card(cid)["zone"],"hand")
                choose_payload(g,"field0" if name=="The Good Stuff" else "base")
                energy, domain, power = PRINTED_COSTS[name]
                self.assertEqual(g.pools[player],{d:n-(energy if d=="energy" else power if d==domain else 0) for d,n in before.items()})
                paid = dict(g.pools[player])
                settle(g)
                self.assertEqual(g.pools[player],paid,"A trigger or finalization charged the card again")
                self.assertEqual(g.pools[1-player],other)

    def test_seeded_vex_cannot_enter_until_four_energy_is_actually_paid(self):
        g = Game(2,{"battlefields":["Abandoned Hall","Sunken Temple"],"record_trace":False})
        for action in (16,16,1,1): g.step(action)
        cid = next(cid for cid in g.hand(0) if g.name(cid)=="Vex, Apathetic")
        g.step(PLAY+cid%40); choose_payload(g,"base")
        self.assertEqual(g.decision["kind"],"payment")
        self.assertEqual(g.card(cid)["zone"],"hand")
        self.assertEqual(len(g.runes[0]),4)
        for count in range(4):
            self.assertFalse(g.is_board(cid))
            action = next(a for a,_,value in g.decision["options"] if value.get("type")=="rune_energy")
            g.step(action)
            self.assertEqual(sum(r["exhausted"] for r in g.runes[0]),count+1)
        self.assertEqual(g.card(cid)["zone"],"base")
        self.assertEqual(g.pools[0],{"energy":0,"calm":0,"chaos":0})

    def test_equip_pays_domain_power_for_every_gear_unit_pair_and_both_seats(self):
        units = [name for name in PERMANENTS if name not in {*EQUIP_DOMAIN,"The Good Stuff"}]
        for player, gear_name, unit_name in itertools.product((0,1), EQUIP_DOMAIN, units):
            with self.subTest(player=player,gear=gear_name,unit=unit_name):
                g = self.fixture(player)
                unit = place(g,unit_name,player,"base",sideboard=unit_name=="Adaptatron")
                gear = place(g,gear_name,player,"base")
                g._ask_window(player); before = dict(g.pools[player])
                g.step(EQUIP+gear%40); choose_payload(g,unit)
                domain = EQUIP_DOMAIN[gear_name]
                self.assertEqual(g.pools[player],{d:n-int(d==domain) for d,n in before.items()})
                self.assertIsNone(g.card(gear)["attached_to"],"Equip must still resolve on the chain")
                settle(g)
                self.assertEqual(g.card(gear)["attached_to"],unit)
                self.assertEqual(g.pools[player]["energy"],before["energy"])
                self.assertEqual(g.pools[player][domain],before[domain]-1)

    def test_hidden_permanents_ignore_printed_cost_without_waiving_hiding_cost(self):
        for player, name, domain in itertools.product((0,1), HIDDEN_CARDS, ("calm","chaos")):
            with self.subTest(player=player,card=name,payment_domain=domain):
                g = self.fixture(player)
                g.pools[player] = {"energy":0,"calm":int(domain=="calm"),"chaos":int(domain=="chaos")}
                place(g,"Scuttle Crab",player,"field0",exhausted=True)
                cid = place(g,name,player,"hand")
                g.controller[0] = player
                g._ask_window(player)
                g.step(HIDE+cid%40); choose_payload(g,0)
                self.assertEqual(g.card(cid)["zone"],"hidden0")
                self.assertEqual(g.pools[player],{"energy":0,"calm":0,"chaos":0})
                # A later-turn hidden permission is free, even with no runes.
                g.runes[player] = []
                g.card(cid)["hidden_turn"] = g.turn-1
                g._ask_window(player)
                g.step(HIDDEN+cid%40); choose_payload(g,"field0")
                self.assertTrue(g.is_board(cid))
                self.assertEqual(g.pools[player],{"energy":0,"calm":0,"chaos":0})

    def test_unfunded_permanents_are_not_legal_plays(self):
        for player,name in itertools.product((0,1),PERMANENTS):
            with self.subTest(player=player,card=name):
                g=self.fixture(player)
                cid=place(g,name,player,"hand",sideboard=name=="Adaptatron")
                g.pools[player]={"energy":0,"calm":0,"chaos":0};g.runes[player]=[]
                g._ask_window(player)
                self.assertNotIn(PLAY+cid%40,g.legal())

    def test_each_spell_pays_printed_cost_before_joining_chain_in_both_seats(self):
        for player,name in itertools.product((0,1),sorted(set(PRINTED_COSTS)-set(PERMANENTS))):
            with self.subTest(player=player,card=name):
                g=self.fixture(player)
                friend=place(g,"Scuttle Crab",player,"base")
                enemy=place(g,"Scuttle Crab",1-player,"field1")
                cid=place(g,name,player,"hand",sideboard=name in {"Abandon","Not So Fast","Star-Crossed"})
                counter=name in {"Defy","Abandon","Not So Fast"}
                if counter:
                    source=place(g,"Flash",1-player,"chain")
                    g.stack.append(g._item("Flash",1-player,source,[friend],kind="spell"))
                    g._chain_active=True
                g._ask_window(player,priority=counter)
                before=dict(g.pools[player]);g.step(PLAY+cid%40)
                target_index=0
                while not any(t["source"]==cid for t in g.stack):
                    d=g.decision
                    if d["kind"]=="cast_target":
                        targets=[enemy] if name=="Charm" else [friend,enemy]
                        choose_payload(g,None if name=="Flash" else targets[target_index]);target_index+=1
                    elif d["kind"]=="cast_location":
                        choose_payload(g,"field0")
                    elif d["kind"]=="show_off":
                        choose_payload(g,None)
                    elif d["kind"]=="cast_chain":
                        g.step(d["options"][0][0])
                    elif d["kind"]=="payment":
                        g.step(d["options"][0][0])
                    else:
                        self.fail(f"Unexpected pre-finalization decision: {d['kind']}")
                energy,domain,power=PRINTED_COSTS[name]
                after=g.pools[player]
                self.assertEqual(before["energy"]-after["energy"],energy)
                self.assertEqual(sum(before[d]-after[d] for d in ("calm","chaos")),power)
                if domain not in {None,"any"}:
                    self.assertEqual(before[domain]-after[domain],power)
                self.assertEqual(g.card(cid)["zone"],"chain")

    def test_deploy_cannot_resolve_or_draw_before_domain_payment(self):
        g = self.fixture()
        g.pools[0] = {"energy":3,"calm":0,"chaos":0}
        g.runes[0] = [{"domain":"chaos","exhausted":True}]
        cid = place(g,"The Good Stuff",0,"hand")
        g._ask_window(0); count = len(g.hand(0))
        g.step(PLAY+cid%40); choose_payload(g,"field1")
        self.assertEqual(g.decision["kind"],"payment")
        self.assertEqual(g.card(cid)["zone"],"hand")
        self.assertEqual(len(g.hand(0)),count)
        g.step(480)
        self.assertEqual(g.card(cid)["zone"],"field1")
        self.assertEqual(g.pools[0],{"energy":0,"calm":0,"chaos":0})
        self.assertEqual(len(g.runes[0]),0)

    def test_deflect_is_actually_paid_for_each_enemy_target_before_finalization(self):
        for player,calm in itertools.product((0,1),range(4)):
            with self.subTest(player=player,calm_payment=calm):
                g=self.fixture(player)
                a=place(g,"Irelia, Fervent",1-player,"base")
                b=place(g,"Vex, Apathetic",1-player,"base")
                cid=place(g,"Defiant Dance",player,"hand")
                # Three generic Power: printed one, plus one for each enemy.
                g.pools[player]={"energy":1,"calm":calm,"chaos":3-calm}
                g.runes[player]=[];g._ask_window(player)
                g.step(PLAY+cid%40);choose_payload(g,a);choose_payload(g,b)
                self.assertEqual(g.pools[player],{"energy":0,"calm":0,"chaos":0})
                self.assertEqual(g.card(cid)["zone"],"chain")

    def test_find_center_discount_and_flow_pay_actual_alternative_cost(self):
        for player,score in itertools.product((0,1),range(8)):
            with self.subTest(player=player,opponent_score=score):
                g=self.fixture(player);g.scores[1-player]=score
                cid=place(g,"Find Your Center",player,"hand")
                before=g.pools[player]["energy"];g._ask_window(player)
                g.step(PLAY+cid%40)
                self.assertEqual(g.pools[player]["energy"],before-(1 if score>=5 else 3))
        from riftbound_zero.game import FLOW
        for player in (0,1):
            with self.subTest(player=player,flow=True):
                g=self.fixture(player);unit=place(g,"Scuttle Crab",player,"base")
                cid=place(g,"Twilight Shroud",player,"trash")
                before=g.pools[player]["energy"];g._ask_window(player)
                g.step(FLOW+cid%40);choose_payload(g,unit)
                self.assertEqual(g.pools[player]["energy"],before-2)
                settle(g)
                self.assertEqual(g.card(cid)["zone"],"banish")

    def test_receipt_audit_replays_the_seeded_payment_path_without_changing_observations(self):
        base = Game(2,{"battlefields":["Abandoned Hall","Sunken Temple"],"record_trace":False})
        audited = LedgerGame(2,{"battlefields":["Abandoned Hall","Sunken Temple"],"record_trace":False})
        for action in (16,16,1,1,102,700,460,461,462,463):
            self.assertEqual(base.legal(),audited.legal())
            self.assertEqual(base.step(action),audited.step(action))
        self.assertEqual(audited.payment_checks["Vex, Apathetic"],1)
        self.assertFalse(audited.payment_receipts)
