import unittest

from sim.compare_revision import balanced_runs, stress_stats


def line(rate=200_000, forced=48):
    return f"100 games [49, 51], 20000 decisions ({forced} forced), 0.100s, {rate} decisions/s, 1000.0 games/s\n"


class BenchmarkTests(unittest.TestCase):
    def test_balanced_order_and_exact_result_groups(self):
        seen = []

        def measure(side):
            seen.append(side)
            return line(rate=len(seen))

        counts, rates = balanced_runs(100, measure)
        self.assertEqual(seen, [0, 1, 1, 0, 1, 0, 0, 1])
        self.assertEqual(rates, [[1, 4, 6, 7], [2, 3, 5, 8]])
        self.assertEqual(counts, "100 games [49, 51], 20000 decisions (48 forced)")

    def test_incomparable_or_incomplete_runs_fail(self):
        with self.assertRaisesRegex(ValueError, "Different stress"):
            balanced_runs(100, lambda side: line(forced=48+side))
        for bad in [line(rate=0), line().replace("100 games", "101 games"), "", line() + "error"]:
            with self.assertRaises(ValueError):
                stress_stats(bad, 100)
