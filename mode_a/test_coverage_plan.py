"""Independent checks for the registration coverage study."""
import csv
import io
from itertools import combinations
from random import Random
import unittest

from sim.coverage_plan import COLUMNS, Deck, ROOT, SCALE, frontier, read, report


class CoverageTests(unittest.TestCase):
    def test_small_cases_against_all_subsets(self):
        rng = Random(73)
        for _ in range(25):
            decks = []
            for i in range(8):
                cards = frozenset(str(n) for n in rng.sample(range(13), rng.randrange(5)))
                decks.append(Deck(i, str(i), cards, cards, tuple(rng.randrange(8) for _ in range(3))))
            caps = tuple(range(11))
            actual = frontier(decks[::-1], caps)
            options = []
            for k in range(9):
                for group in combinations(decks, k):
                    placed = tuple(d.place for d in group)
                    costs = len(set().union(*(d.gaps for d in group)))
                    mass = tuple(sum(d.mass[c] for d in group) for c in range(3))
                    options.append((placed, costs, mass, mass+(min(mass),)))
            for index, scenario in enumerate((*COLUMNS, "worst_case")):
                for budget in caps:
                    best = min((r for r in options if r[1] <= budget),
                               key=lambda r: (-r[3][index], r[1], r[0]))
                    plan = actual[scenario, budget]
                    self.assertEqual((plan.places, plan.count, plan.mass), best[:3])

    def test_scenario_accounting_and_no_double_counting(self):
        decks = read()
        self.assertEqual(len(decks), 29)
        self.assertEqual(len(set().union(*(d.gaps for d in decks))), 313)
        self.assertEqual(len(set().union(*(d.names for d in decks))), 347)
        self.assertEqual(len({d.legend for d in decks}), 28)
        self.assertEqual(sum(d.mass[0] for d in decks if d.legend == "Kennen"), int(.04854862*SCALE))
        self.assertTrue(all(sum(d.mass[i] for d in decks) < SCALE for i in range(3)))
        plans = frontier(decks, (0, 6, 19, 37, 49))
        for objective in (*COLUMNS, "worst_case"):
            for cap, places in [(0, ()), (6, (9,)), (19, (7, 9)),
                                (37, (6, 7, 9)), (49, (6, 7, 9, 24))]:
                self.assertEqual(plans[objective, cap].places, places)
                self.assertEqual(plans[objective, cap].count, cap)
        self.assertEqual(plans["na", 19].mass, (24168888, 31423788, 21855614))

    def test_report_matches_code_and_increases_at_larger_budgets(self):
        text = report(read())
        self.assertEqual(text, (ROOT / "coverage_plan.csv").read_text(encoding="utf8"))
        prev = {}
        for row in csv.DictReader(io.StringIO(text)):
            self.assertLessEqual(int(row["distinct_gaps"]), int(row["budget"]))
            obj = row["objective"]
            mass = {k: float(row[k+"_proxy"]) for k in COLUMNS}
            score = mass.get(obj, min(mass.values()))
            self.assertGreaterEqual(score, prev.get(obj, 0))
            prev[obj] = score

    def test_invalid_inputs_rejected(self):
        for caps in [(), (-1,), (101,)]:
            with self.assertRaises(ValueError):
                frontier([], caps)
        with self.assertRaises(ValueError):
            frontier([read()[0]]*2)
