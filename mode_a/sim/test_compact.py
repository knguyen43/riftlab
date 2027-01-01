"""Run with python -B -m unittest mode_a.sim.test_compact after the native build."""
import random
import unittest

import numpy as np

from mode_a.compact import (
    CARDS, EXTRA, GLOBAL, IDS, WIDTH, actor_indices, assert_compatible, global_indices,
)


class Compact(unittest.TestCase):
    def test_global_indices_are_absolute_and_ordered(self):
        kept, actor = global_indices(), actor_indices()
        self.assertEqual(kept.dtype, np.int64)
        self.assertEqual(actor.dtype, np.int64)
        self.assertTrue((np.diff(actor) > 0).all())
        np.testing.assert_array_equal(actor[CARDS * 34:-82], kept)
        np.testing.assert_array_equal(actor[-82:], np.arange(IDS, WIDTH))
        self.assertEqual(len(kept), 5124)
        self.assertEqual(len(actor), 7926)
        # Exercise the end of each reserved slot range independently of
        # whether a particular game generated that many simultaneous items.
        for column in [GLOBAL + 275, GLOBAL + 2888, EXTRA + 320 + 48*24 - 1,
                       EXTRA + 2600 + 127*16, IDS - 124, IDS - 116, IDS - 1]:
            self.assertIn(column, kept)

    def test_detects_new_abi_writers_and_rejects_already_packed_rows(self):
        rows = np.zeros((3, WIDTH), dtype=np.float32)
        assert_compatible(rows)
        with self.assertRaisesRegex(ValueError, "width"):
            assert_compatible(rows[:, actor_indices()])
        for col in [GLOBAL + 15, EXTRA + 1560, EXTRA + 2601,
                    EXTRA + 4680, EXTRA + 5320, EXTRA + 5840]:
            rows[2, col] = -1
            with self.assertRaisesRegex(ValueError, str(col)):
                assert_compatible(rows)
            rows[2, col] = 0

    def test_every_registered_list_round_trips_complete_games(self):
        from mode_a.generalist import RANKS, Table

        kept = actor_indices()
        choices = random.Random(712013)
        observed = []

        def verify():
            rows = np.stack(observed)
            packed = rows[:, kept]
            assert_compatible(rows)
            restored = np.zeros_like(rows)
            restored[:, kept] = packed
            # Compact input does not carry the legacy 30-way one-hot. Its
            # information is recoverable from the visibility-masked ID.
            ids = packed[:, -82:-2].astype(int)
            batch, slot = np.nonzero((ids > 0) & (ids <= 30))
            restored[batch, slot*64 + ids[batch, slot]-1] = 1
            np.testing.assert_array_equal(restored, rows)
            observed.clear()

        for j, rank in enumerate(RANKS):
            game = Table(112024 + j, j % 2, rank, RANKS[j-1])
            try:
                while game.winner < 0:
                    observed.append(game.observe())
                    if len(observed) == 32:
                        verify()
                    game.step(choices.choice(game.legal()))
            finally:
                game.free()
        if observed:
            verify()
