"""Synthetic paired scores with known normalization and treatment effects."""
import csv
import json
import tempfile
import unittest
from pathlib import Path

from mode_a.report_v2 import DEALS, PAIRED, compare


class V2Report(unittest.TestCase):
    def test_three_independent_v1_comparisons(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            seeds = [21, 42, 63]
            for outcome, seed in enumerate(seeds):
                trial = root/str(seed)
                trial.mkdir()
                config = dict(seed=seed, budget=3600, arms=PAIRED)
                (trial/"config.json").write_text(json.dumps(config))
                for arm in PAIRED:
                    path = trial/arm
                    path.mkdir()
                    row = dict(arm=arm, seed=seed, params=12, width=5, seconds=3600,
                               source=102736, decisions=1000, games=10)
                    (path/"train.json").write_text(json.dumps(row))
                    for rival in (["start"] if arm == "v1" else ["start", "v1"]):
                        pairs = ([outcome] if rival == "v1" else [1]) * DEALS
                        doc = dict(seed=seed, arm=arm, rival=rival, wins=sum(pairs),
                                   games=2*DEALS, pairs=pairs)
                        (path/f"vs-{rival}.json").write_text(json.dumps(doc))
            report = compare(root, seeds, root/"out")
            self.assertEqual(tuple(r["arm"] for r in report), PAIRED)
            self.assertEqual(report[-1]["games"], 30)
            self.assertEqual(report[-1]["vs_trained_v1_pct"], 50)
            with (root/"out/increments.csv").open() as f:
                row, = csv.DictReader(f)
                self.assertEqual([int(row[f"wins_{s}"]) for s in seeds], [0, DEALS, 2*DEALS])
            with (root/"out/paired.csv").open() as f:
                rows = list(csv.DictReader(f))
                self.assertEqual([float(r["direct_pct"]) for r in rows], [0, 50, 100])
                self.assertEqual([float(r["net_vs_v1_pp_h"]) for r in rows], [0, 0, 0])
            config["budget"] = 180
            (trial/"config.json").write_text(json.dumps(config))
            with self.assertRaisesRegex(ValueError, "Incompatible trials"):
                compare(root, seeds, root/"out")

    def test_paired_design_and_duration(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            trial = root/"101"
            trial.mkdir()
            (trial/"config.json").write_text(json.dumps(dict(seed=101, budget=180)))
            for arm in ("v1", "compact", "cards", "adapters", "compact_cards", "v2"):
                path = trial/arm
                path.mkdir()
                row = dict(arm=arm, seed=101, params=12, width=5, seconds=180, source=120000,
                           decisions=1000, games=10)
                (path/"train.json").write_text(json.dumps(row))
                rivals = ["start"]
                if arm != "v1":
                    rivals.append("v1")
                if arm in ("compact_cards", "v2"):
                    rivals.append("compact" if arm == "compact_cards" else "compact_cards")
                for rival in rivals:
                    # Every two paired deals have one extra win for V2.
                    pairs = ([1, 2] if rival == "start" and arm == "v2" else [1, 1]) * (DEALS//2)
                    doc = dict(seed=101, arm=arm, rival=rival, wins=sum(pairs),
                               games=2*DEALS, pairs=pairs)
                    (path/f"vs-{rival}.json").write_text(json.dumps(doc))
            report = compare(root, [101], root/"out")
            self.assertEqual(report[0]["gain_pp_h"], 0)
            self.assertEqual(report[-1]["games_h"], 200)
            self.assertEqual(report[-1]["vs_source_pct"], 75)
            self.assertEqual(report[-1]["vs_trained_v1_pct"], 50)
            self.assertEqual(report[-1]["net_vs_v1_pp_h_lo"], 500)
            with (root/"out/blocks.csv").open() as handle:
                blocks = [row for row in csv.DictReader(handle) if row["rival"] == "start"]
                self.assertEqual(sum(int(row["games"]) for row in blocks), 2*DEALS)
                self.assertEqual(sum(int(row["v2"]) for row in blocks), 3*DEALS//2)
            with self.assertRaises(ValueError):
                compare(root, [101, 101], root/"out")
            doc["pairs"].pop()
            (path/"vs-compact_cards.json").write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValueError, "Invalid pairs"):
                compare(root, [101], root/"out")
