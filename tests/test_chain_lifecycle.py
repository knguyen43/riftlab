"""Public-action chain boundaries; CR337.2--4, 339 and 340.4."""
import itertools
import unittest

from riftbound_zero.game import PASS, PLAY, HIDDEN, SKIP
from test_game import fresh, place, choose_payload


class ChainLifecycleConformance(unittest.TestCase):
    def test_hidden_unit_resolving_immediately_breaks_previous_priority_pass(self):
        """CR339: a played permanent breaks the pass sequence even if it resolves immediately."""
        for player,name in itertools.product((0,1),("Evelynn, Entrancing","Tideturner")):
            with self.subTest(player=player,card=name):
                g=fresh()
                g.current_turn_player=player
                place(g,"Scuttle Crab",1-player,"field0")
                g.controller[0]=1-player
                hidden=place(g,name,1-player,"hidden0")
                g.card(hidden)["hidden_turn"]=g.turn-1
                flash=place(g,"Flash",player,"hand")
                g._ask_window(player)
                g.step(PLAY+flash%40);choose_payload(g,None)
                self.assertEqual(g.stack[-1]["name"],"Flash")
                g.step(PASS)
                self.assertEqual(g._priority_passes,1)
                self.assertEqual(g.to_move,1-player)
                g.step(HIDDEN+hidden%40);choose_payload(g,"field0")
                if name=="Tideturner":
                    self.assertEqual(g.decision["kind"],"trigger_target")
                    g.step(SKIP)
                self.assertEqual(g.card(hidden)["zone"],"field0")
                self.assertEqual(g._priority_passes,0)
                self.assertEqual(g.to_move,player,"Newest remaining item controller receives priority")
                g.step(PASS)
                self.assertEqual(g.card(flash)["zone"],"chain","One pass after a new play cannot resolve Flash")
                self.assertEqual(g.to_move,1-player)
                g.step(PASS)
                self.assertEqual(g.card(flash)["zone"],"trash")


if __name__=="__main__":
    unittest.main()
