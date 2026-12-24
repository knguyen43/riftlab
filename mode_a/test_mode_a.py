import json
import unittest

from aggregate import aggregate
from budget import project
from decks import check, decks
from forecast import DATA, forecast, screen, snapshots, swiss, weights


class DataTests(unittest.TestCase):
    def setUp(self):
        self.events = snapshots()

    def test_pilot_units_are_not_hours(self):
        pilot = project(30, 1000, 100_000, units=5)
        self.assertEqual(pilot["games per 50 Colab units"], 10_000)
        self.assertEqual(pilot["hours to target"], 50)
        self.assertEqual(project(30, 1000, 100_000, hourly=0.5)["USD to target"], 25)

    def test_public_sources_reconcile(self):
        self.assertEqual(sum(e["players"] for e in self.events.values()), 2420)
        self.assertEqual(sum(e["field"].get("Unknown", 0) for e in self.events.values()), 122)
        for e in self.events.values():
            if "records" not in e:
                continue
            self.assertEqual(sum(e["breakdown"].values()), e["records"])
            self.assertEqual(sum(n for a, b, n in e["winner_loser_count"]), e["breakdown"]["decisive_nonmirror"])
            for a, b, n in e["winner_loser_count"]:
                self.assertTrue(a != b and a in e["field"] and b in e["field"] and n > 0)
                self.assertNotIn("Unknown", (a, b))

    def test_filter_opening_field(self):
        players = [{"esportsTeamId": i, "player": {"tournamentConfig": {"deck": {"legend": str(i)}}}}
                   for i in range(3)]
        results = [{"esportsTeamId": 0, "outcome": "LOSS"}, {"esportsTeamId": 1, "outcome": "WIN"}]
        matches = [{"esportsMatchId": "played", "teamOutcomes": results},
                   {"esportsMatchId": "bye", "teamOutcomes": results[:1]}]
        rounds = [{"roundNumber": 1, "endOfRoundStandings": [{"esportsTeamId": i} for i in (0, 1)],
                   "matches": matches}]
        actual = aggregate(players, rounds, {"0": "A", "1": "B"}, 2)
        self.assertEqual(actual["field"], {"A": 1, "B": 1})
        self.assertEqual(actual["winner_loser_count"], [["B", "A", 1]])
        self.assertEqual(actual["breakdown"]["bye_or_outside_field"], 1)

    def test_shares(self):
        for events in (self.events, {k: e for k, e in self.events.items() if e["country"] == "US"}):
            self.assertAlmostEqual(sum(weights(events).values()), 1)
            self.assertAlmostEqual(sum(forecast(events).values()), 1)
            self.assertGreater(forecast(events)["Unknown"], 0)
        self.assertEqual(len(forecast(self.events)), 53)

    def test_size_and_recency(self):
        base = dict(kind="open", date="2026-12-22", weekend="a", players=500)
        w = weights({"a": base, "b": dict(base, weekend="b", date="2026-12-01"),
                     "c": dict(base, weekend="c", players=499)})
        self.assertAlmostEqual(w["a"] / w["b"], 2)
        self.assertGreater(w["a"] / w["c"], 1.5)

    def test_matchup_direction_and_unobserved_pairs(self):
        counts = swiss(self.events)
        self.assertEqual(sum(counts.values()), 6092)
        self.assertEqual((counts["Rek'Sai", "Irelia"], counts["Irelia", "Rek'Sai"]), (42, 24))
        self.assertEqual(screen("Unseen", forecast(self.events), counts), (0.5, 0))
        field = {"Kai'Sa": 1}
        self.assertAlmostEqual(screen("Rek'Sai", field, counts)[0], (17 + 10) / (53 + 20))

    def test_source_list_and_adjustment(self):
        original = json.loads((DATA / "vegas_lists.json").read_text(encoding="utf-8"))["lists"]
        seeds = list(decks())
        self.assertEqual((len(seeds), len({next(iter(d["Legend"])) for d in seeds})), (29, 28))
        self.assertEqual([d["rank"] for d in seeds if "note" in d], [7])
        self.assertEqual(next(d for d in original if d["rank"] == 7)["Main Deck"]["Vex, Apathetic"], 2)
        self.assertEqual(next(d for d in seeds if d["rank"] == 7)["Main Deck"]["Vex, Apathetic"], 1)
        with self.assertRaises(ValueError):
            check(dict(seeds[0], Sideboard={"Called Shot": 1}))
        with self.assertRaises(ValueError):
            check(dict(seeds[0], Sideboard={"Carrion Dredger": 1}))


if __name__ == "__main__":
    unittest.main()
