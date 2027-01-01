"""Offline checks for static generalist features. No native library required."""
import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from mode_a import card_knowledge as cards


class CardKnowledge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = cards.card_features()

    def bits(self, name):
        row = self.table[cards.CARD_NAMES.index(name)]
        return {k for k, v in zip(cards.FEATURE_NAMES, row) if v}

    def test_complete_registered_order_and_unknown(self):
        with (cards.SIM/"registrations.tsv").open(encoding="utf8") as f:
            slots = list(csv.reader(f, delimiter="\t"))
        self.assertEqual(set(cards.CARD_NAMES[1:]), {s[2] for s in slots})
        legends = {s[2] for s in slots if s[1] == "Legend"}
        self.assertEqual(len(legends), 28)
        self.assertEqual(legends, {n for n in cards.CARD_NAMES if "legend" in self.bits(n)})
        self.assertEqual(len(set(cards.FEATURE_NAMES)), len(cards.FEATURE_NAMES))
        self.assertEqual(self.table.shape, (348, len(cards.FEATURE_NAMES)))
        self.assertEqual(self.table.dtype, np.float32)
        self.assertTrue(np.isfinite(self.table).all())
        self.assertFalse(self.table[0].any())
        self.assertTrue(self.table[1:].any(axis=1).all())
        self.assertTrue(self.table.any(axis=0).all())
        self.assertTrue(np.isin(self.table[:, 3:], [0, 1]).all())
        np.testing.assert_array_equal(cards.card_features(), self.table)

    def test_timing_and_shared_effects(self):
        self.assertTrue({"reaction", "counter"} <= self.bits("Defy"))
        self.assertNotIn("surcharge", self.bits("Defy"))
        self.assertTrue({"draw", "kw_deathknell", "trigger_play"} <= self.bits("Scuttle Crab"))
        self.assertTrue({"draw", "reaction", "bonus"} <= self.bits("Discipline"))
        self.assertIn("damage", self.bits("Falling Star"))
        self.assertIn("discount", self.bits("Sky Splitter"))
        self.assertTrue({"chaos", "kw_deploy"} <= self.bits("The Good Stuff"))
        self.assertNotIn("body", self.bits("The Good Stuff"))
        self.assertTrue({"gear", "equipment", "replacement", "recall"}
                        <= self.bits("Guardian Angel"))
        self.assertNotIn("conquer", self.bits("Scuttle Crab"))
        self.assertFalse({"ready", "recall"} & self.bits("Calm Rune"))

    def test_tags_must_keep_card_ids_and_print_codes(self):
        rows = cards.MECHANICS.read_text(encoding="utf8").splitlines()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"changed.tsv"
            with patch.object(cards, "MECHANICS", path):
                path.write_text("\n".join(rows[::-1]), encoding="utf8")
                with self.assertRaisesRegex(ValueError, "Rust IDs"):
                    cards.card_features()
                fields = rows[1].split("\t")
                fields[1] = "wrong-print"
                rows[1] = "\t".join(fields)
                path.write_text("\n".join(rows), encoding="utf8")
                with self.assertRaisesRegex(ValueError, "Factual attributes"):
                    cards.card_features()


if __name__ == "__main__":
    unittest.main()
