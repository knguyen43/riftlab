"""Hand-checkable and exhaustive fixtures for the original rules helpers."""

from collections import Counter
from itertools import combinations, product
import unittest

from riftbound_zero.rules import enumerate_payments, score_event


def rune(domain="calm", exhausted=False):
    return {"domain": domain, "exhausted": exhausted}


def outcome(board, plan):
    spent = set(plan["exhaust"])
    recycled = set(plan["recycle"])
    counts = Counter(
        (entry["domain"], entry["exhausted"] or index in spent)
        for index, entry in enumerate(board) if index not in recycled
    )
    return tuple(counts[(domain, exhausted)] for domain in ("calm", "chaos")
                 for exhausted in (False, True))


def brute_outcomes(board, energy, calm, chaos, rainbow):
    ready = [i for i, card in enumerate(board) if not card["exhausted"]]
    totals = set()
    for exhausted in combinations(ready, energy):
        for recycled in combinations(range(len(board)), calm + chaos + rainbow):
            supplied = Counter(board[i]["domain"] for i in recycled)
            if supplied["calm"] < calm or supplied["chaos"] < chaos:
                continue
            totals.add(outcome(board, {"exhaust": exhausted, "recycle": recycled}))
    return totals


class PaymentsTest(unittest.TestCase):
    def test_same_ready_rune_can_supply_energy_then_power(self):
        board = [rune()]
        self.assertEqual(enumerate_payments(board, 1, {"calm": 1}),
                         [{"exhaust": [0], "recycle": [0]}])
        self.assertEqual(board, [rune()])

    def test_exhausted_rune_can_supply_power_but_not_energy(self):
        board = [rune("chaos", True)]
        self.assertEqual(enumerate_payments(board, 0, {"chaos": 1}),
                         [{"exhaust": [], "recycle": [0]}])
        self.assertEqual(enumerate_payments(board, 1), [])

    def test_ready_direct_recycle_and_empty_cost(self):
        board = [rune()]
        self.assertEqual(enumerate_payments(board, power={"calm": 1}),
                         [{"exhaust": [], "recycle": [0]}])
        self.assertEqual(enumerate_payments([], 0), [{"exhaust": [], "recycle": []}])

    def test_specific_power_and_rainbow_allocations_preserve_domain_choices(self):
        board = [rune("calm"), rune("calm"), rune("chaos")]
        plans = enumerate_payments(board, power={"calm": 1}, rainbow=1)
        self.assertEqual({tuple(Counter(board[i]["domain"] for i in plan["recycle"])[d]
                                    for d in ("calm", "chaos")) for plan in plans},
                         {(2, 0), (1, 1)})
        self.assertEqual(enumerate_payments([rune("chaos")], power={"calm": 1}), [])

    def test_identical_runes_are_deduplicated_but_resource_outcomes_are_not(self):
        board = [rune(), rune()]
        self.assertEqual(len(enumerate_payments(board, energy=1)), 1)
        plans = enumerate_payments(board, energy=1, power={"calm": 1})
        self.assertEqual(len(plans), 2)
        self.assertEqual(len({outcome(board, plan) for plan in plans}), 2)
        # One line exhausts then recycles the same rune; another leaves the kept
        # rune exhausted. We deliberately do not prune legal outcomes by value.
        self.assertEqual({outcome(board, plan) for plan in plans}, {(1, 0, 0, 0), (0, 1, 0, 0)})

    def test_count_enumerator_matches_every_physical_payment_on_small_boards(self):
        types = [rune("calm"), rune("calm", True), rune("chaos"), rune("chaos", True)]
        for size in range(4):
            for indices in product(range(4), repeat=size):
                board = [types[index] for index in indices]
                for energy in range(size + 1):
                    for calm in range(size + 1):
                        for chaos in range(size - calm + 1):
                            for rainbow in range(size - calm - chaos + 1):
                                plans = enumerate_payments(board, energy, {"calm": calm, "chaos": chaos}, rainbow)
                                actual = [outcome(board, plan) for plan in plans]
                                expected = brute_outcomes(board, energy, calm, chaos, rainbow)
                                self.assertEqual(set(actual), expected)
                                self.assertEqual(len(actual), len(set(actual)))
                                for plan in plans:
                                    self.assertEqual(len(plan["exhaust"]), energy)
                                    self.assertEqual(len(plan["recycle"]), calm + chaos + rainbow)
                                    self.assertTrue(all(not board[i]["exhausted"] for i in plan["exhaust"]))

    def test_invalid_boards_and_costs_are_rejected(self):
        for args in [([], -1), ([], True), ([rune("body")],), ([{"domain": "calm"}],),
                     ([{"domain": "calm", "exhausted": 0}],), ("calm",)]:
            with self.assertRaises(ValueError):
                enumerate_payments(*args)
        for kwargs in ({"power": {"body": 1}}, {"power": {"calm": -1}}, {"rainbow": 0.5}):
            with self.assertRaises(ValueError):
                enumerate_payments([], **kwargs)


class ScoringTest(unittest.TestCase):
    def test_holding_and_conquering_share_once_per_field_per_turn(self):
        prior = set()
        first = score_event(2, prior, "hold", "a", battlefield_ids={"a", "b"})
        second = score_event(first["score"], first["scored_fields"], "conquer", "a")
        self.assertEqual(prior, set())
        self.assertEqual(first["score"], 3)
        self.assertEqual(second["score"], 3)
        self.assertEqual(second["draw"], 0)
        self.assertFalse(second["scored"])

    def test_hold_can_score_final_point_without_other_field(self):
        result = score_event(7, set(), "hold", "a", battlefield_ids={"a", "b"})
        self.assertEqual(result["score"], 8)
        self.assertTrue(result["won"])
        self.assertEqual(result["draw"], 0)

    def test_first_final_conquer_draws_but_marks_field(self):
        first = score_event(7, set(), "conquer", "a", battlefield_ids={"a", "b"})
        self.assertEqual(first["score"], 7)
        self.assertEqual(first["draw"], 1)
        self.assertEqual(first["scored_fields"], frozenset({"a"}))
        repeat = score_event(7, first["scored_fields"], "conquer", "a", battlefield_ids={"a", "b"})
        self.assertEqual(repeat["draw"], 0)
        final = score_event(7, first["scored_fields"], "conquer", "b", battlefield_ids={"a", "b"})
        self.assertEqual(final["score"], 8)
        self.assertTrue(final["won"])

    def test_earlier_hold_counts_for_final_conquest(self):
        result = score_event(7, {"a"}, "conquer", "b", battlefield_ids={"a", "b"})
        self.assertTrue(result["won"])
        self.assertEqual(result["points_gained"], 1)

    def test_conquer_below_final_point_scores_normally(self):
        result = score_event(6, set(), "conquer", "a")
        self.assertEqual(result["score"], 7)
        self.assertEqual(result["draw"], 0)

    def test_direct_card_point_does_not_mark_field_and_can_win(self):
        result = score_event(7, {"a"}, "card")
        self.assertEqual(result["score"], 8)
        self.assertEqual(result["scored_fields"], frozenset({"a"}))
        self.assertTrue(result["won"])

    def test_above_threshold_conquest_still_applies_final_point_rule_and_bad_inputs_fail(self):
        result = score_event(8, set(), "conquer", "a")
        self.assertEqual(result["points_gained"], 0)
        self.assertEqual(result["draw"], 1)
        self.assertTrue(result["won"])
        for args in [(-1, set(), "hold", "a"), (1, set(), "attack", "a"), (1, set(), "hold")]:
            with self.assertRaises(ValueError):
                score_event(*args)
        with self.assertRaises(ValueError):
            score_event(7, set(), "conquer", "z", battlefield_ids={"a", "b"})


if __name__ == "__main__":
    unittest.main()
