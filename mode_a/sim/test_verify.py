"""Run after building the native library with python -m unittest mode_a.sim.test_verify."""
import unittest

from mode_a.sim.verify import SetupReference, trace


class ReplacementOrderTests(unittest.TestCase):
    def test_replacements_precede_ordinary_deaths(self):
        for first in (0, 1):
            for protected in (0, 1):
                for units in (1, 2):
                    with self.subTest(first=first, protected=protected, units=units):
                        game = SetupReference(88, {"first_player": first})
                        for action in (40, 41, 16, 16):
                            game.step(action)

                        def place(player, name):
                            cid = next(i for i, card in game.cards.items()
                                       if card["owner"] == player and game.name(i) == name
                                       and card["zone"] in {"hand", "deck"})
                            if cid in game.deck[player]:
                                game.deck[player].remove(cid)
                            game.card(cid)["zone"] = "field0"
                            return cid

                        ordinary = place(1 - protected, "Scuttle Crab")
                        targets = [place(protected, "Scuttle Crab") for _ in range(units)]
                        for i in range(2):
                            game.attach(place(protected, "Guardian Angel"), targets[i % units])
                        for cid in [ordinary, *targets]:
                            game.card(cid)["damage"] = game.might(cid)
                        game.decision = None
                        self.assertTrue(game._cleanup())
                        self.assertEqual(game.decision["kind"], "guardian")
                        self.assertEqual(game.decision["player"], protected)
                        self.assertEqual(len(game.legal()), 2)
                        self.assertTrue(all(game.is_board(i) for i in [ordinary, *targets]))
                        self.assertFalse(game.pending)
                        if units == 2:
                            self.assertEqual([v for _, _, v in game.decision["options"]], targets)
                        else:
                            self.assertEqual(game.decision["context"]["unit"], targets[0])

    def test_fresh_seed_replacement_traces(self):
        for seed in (71_000_068, 71_000_080):
            with self.subTest(seed=seed):
                trace(seed)
