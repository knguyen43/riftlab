"""Run explicitly after building the release DLL, with PyTorch installed."""
import unittest
import itertools
import random

import numpy as np
import torch

from mode_a.ppo import RANKS, Table, Generalist, advantages, game_stream, n, pack, play, schedule, update


class Pilot(unittest.TestCase):
    def test_continuation_matches_pilot_schedule(self):
        seed = 29103927
        rng = random.Random(seed)
        block = list(itertools.product(range(2), RANKS, RANKS))
        expected = []
        while len(expected) < 102000:
            rng.shuffle(block)
            expected.extend((seed+i, *s) for i, s in enumerate(block, len(expected)))
        for start in (0, 1682, 100000):
            resumed = list(itertools.islice(game_stream(seed, start), 2000))
            self.assertEqual(resumed, expected[start:start+2000])

    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        torch.manual_seed(12)

    def test_all_starts_and_cards(self):
        games = schedule(123, 1682)
        self.assertEqual({x[1:] for x in games}, set(itertools.product(range(2), RANKS, RANKS)))
        for spec in games:
            g = Table(*spec)
            row = g.observe()
            self.assertTrue(np.isfinite(row).all())
            self.assertTrue((row[-2:] > 0).all())
            g.free()

    def test_opponent_resampling_preserves_policy(self):
        model = Generalist()
        rng = np.random.default_rng(99)
        rows, menus = [], []
        for j, rank in enumerate(RANKS):
            t = Table(j, j % 2, rank, RANKS[j-1])
            for i in range(64):
                menu = t.decision()
                if not menu:
                    break
                if i % 8 == 3:
                    row = t.observe()
                    self.assertFalse(((row[:5120].reshape(80,64).sum(1)==0) &
                                      (row[16384:16464] != 0)).any())
                    clone = n._clone(t.g)
                    try:
                        self.assertEqual(n._transition(clone, t.seat, 5321+i, True), 0)
                        sampled = np.empty_like(row)
                        from mode_a.generalist import _actor
                        self.assertTrue(_actor(clone, sampled.ctypes.data, sampled.size))
                        np.testing.assert_array_equal(row, sampled)
                        count = n._legal(clone, t.buffer, n.NUM_ACTIONS, True)
                        self.assertEqual(menu, t.buffer[:count])
                    finally:
                        n._free(clone)
                    rows.append(row)
                    menus.append(menu)
                t.step(int(rng.choice(menu)))
            t.free()
        padded = pack(menus)
        logits, value = model(torch.from_numpy(np.stack(rows)), padded)
        self.assertTrue(torch.isfinite(value).all())
        self.assertTrue(torch.isfinite(logits[padded >= 0]).all())
        self.assertTrue((logits.softmax(1)[padded < 0] == 0).all())

    def test_perspective_across_passes(self):
        rows = [[p, None, [], 0, 0, .2] for p in (0, 1, 1, 0, 1)]
        advantages(rows, 1, 1)
        np.testing.assert_allclose([r[-1] for r in rows], [-1,1,1,-1,1])

    def test_optimizer_changes_both_heads_and_card_embeddings(self):
        model = Generalist()
        watched = [model.query.weight, model.value[0].weight, model.card.weight]
        before = [p.detach().clone() for p in watched]
        wins, rows, steps = play(schedule(712, 4), model, np.random.default_rng(12))
        self.assertEqual(len(wins),4)
        self.assertGreater(steps,len(rows))
        self.assertTrue(all(len(row[2]) > 1 for row in rows))
        stats = update(model, torch.optim.Adam(model.parameters()), rows)
        self.assertTrue(all(np.isfinite(x) for x in stats.values()))
        for old, new in zip(before, watched):
            self.assertFalse(torch.equal(old,new))
