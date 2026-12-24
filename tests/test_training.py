import copy
from pathlib import Path
import random
import tempfile
import unittest

import numpy as np
import torch

from riftbound_zero.game import Game
from riftbound_zero.search import NUM_FEATURES, search, verify_core_pin
from riftbound_zero.network import make_network, Evaluator, save_checkpoint, load_checkpoint
from riftbound_zero.train import episode, optimize, write_shard, read_shard


class TakeTwo:
    """Tiny solved test game to verify the real search's seat-value backup."""
    n_players, team_size, deferred, aborted = 2, 1, False, False

    def __init__(self, seed=0, config=None):
        self.left, self.to_move, self.over, self.winner = 2, seed % 2, False, None

    def legal(self):
        return list(range(min(2, self.left))) if not self.over else []

    def step(self, action):
        assert action in self.legal()
        self.left -= action + 1
        if self.left == 0:
            self.over, self.winner = True, self.to_move
        else:
            self.to_move = 1 - self.to_move
        return []

    def result(self):
        return [float(self.winner == p) for p in (0, 1)]

    def encode(self, viewer):
        x = np.zeros(NUM_FEATURES, np.float32)
        x[0], x[1] = self.left / 2, float(viewer == self.to_move)
        return x

    def clone(self):
        return copy.deepcopy(self)

    def determinize(self, viewer, seed):
        pass

    def margin(self, seat):
        return 0


def uniform(features, legal, players):
    return np.full(len(legal), 1 / len(legal)), np.array([0.5, 0.5]), np.zeros(2)


class SearchAndTrainingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def test_pinned_core_is_real_and_unmodified(self):
        self.assertEqual(verify_core_pin(), "9538e15d1b1239e5ea49570b23e39713dcbd4363")

    def test_actual_core_search_finds_terminal_win_from_either_seat(self):
        for seat in (0, 1):
            r = search(TakeTwo(seed=seat), uniform, simulations=48, seed=12)
            self.assertEqual(r.choose(np.random.default_rng(1)), 1)
            self.assertGreater(r.win[seat], 0.8)
            self.assertAlmostEqual(float(r.policy.sum()), 1)

    def test_completed_episode_has_true_terminal_labels_and_truncation_has_none(self):
        result = episode(TakeTwo, uniform, seed=2, simulations=24, max_decisions=5)
        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["samples"])
        for row in result["samples"]:
            self.assertEqual(float(row["value"][0]), result["outcome"][row["player"]])
        result = episode(TakeTwo, uniform, seed=2, simulations=1, max_decisions=0)
        self.assertEqual(result["status"], "truncated")
        self.assertEqual(result["samples"], [])
        self.assertIsNone(result["outcome"])

    def test_failed_engine_never_produces_training_rows(self):
        class Broken(TakeTwo):
            def step(self, action):
                raise RuntimeError("unsupported test mechanic")
        result = episode(Broken, uniform, seed=2, simulations=1, max_decisions=5)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["samples"], [])
        self.assertIn("unsupported test mechanic", result["error"])

    def test_checkpoint_roundtrip_and_provenance_mismatch_rejected(self):
        model = make_network(hidden=16, blocks=1)
        provenance = {"engine": "fixture-v1", "cards": "frozen"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "checkpoint.pt"
            save_checkpoint(path, model, provenance=provenance, iteration=2)
            loaded, payload = load_checkpoint(path, provenance=provenance)
            self.assertEqual(payload["iteration"], 2)
            for key, weights in model.state_dict().items():
                torch.testing.assert_close(weights, loaded.state_dict()[key], rtol=0, atol=0)
            with self.assertRaises(ValueError):
                load_checkpoint(path, provenance={"engine": "changed"})

    def test_sparse_shard_roundtrip_and_finite_gradient_update(self):
        result = episode(TakeTwo, uniform, seed=0, simulations=24, max_decisions=5)
        rows = result["samples"]
        model = make_network(hidden=16, blocks=0)
        before = {k: v.clone() for k, v in model.state_dict().items()}
        optimizer = torch.optim.AdamW(model.parameters(), lr=0.005)
        metrics = optimize(model, optimizer, rows, steps=3, batch_size=4, rng=np.random.default_rng(4))
        self.assertEqual(metrics["steps"], 3)
        self.assertTrue(np.isfinite(metrics["total_loss"]))
        self.assertTrue(any(not torch.equal(v, before[k]) for k, v in model.state_dict().items()))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.npz"
            write_shard(path, rows, {"fixture": 1})
            saved = read_shard(path, {"fixture": 1})
            np.testing.assert_array_equal(saved[0]["policy"], rows[0]["policy"])
            with self.assertRaises(ValueError):
                read_shard(path, {"fixture": 2})

    def test_real_irelia_search_preserves_game_and_masks_legal_actions(self):
        g = Game(123, {"record_trace": False})
        before = g.encode(0).copy()
        r = search(g, Evaluator(make_network(hidden=16, blocks=0)), simulations=4)
        self.assertEqual(list(r.actions), g.legal())
        np.testing.assert_array_equal(before, g.encode(0))
        self.assertEqual(before.shape, (8192,))


if __name__ == "__main__":
    unittest.main()
