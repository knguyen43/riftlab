"""Run after the release build with python -B -m unittest mode_a.sim.test_v2."""
import itertools
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

import numpy as np
import torch

from mode_a import ppo, compact, bench_v2
from mode_a.bench_v2 import panel, parity
from mode_a.card_knowledge import CARD_NAMES
from mode_a.generalist import Generalist, RANKS, Table, _actor, n
from mode_a.v2 import ARMS, V2, signature, warm_start


class V2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        torch.manual_seed(53)
        source = Generalist()
        opt = torch.optim.Adam(source.parameters(), lr=.00025)
        _, rows, _ = ppo.play(ppo.schedule(156, 3), source, np.random.default_rng(92))
        ppo.update(source, opt, rows)
        cls.source = source
        cls.state = {"model": source.state_dict(), "optim": opt.state_dict()}

    def test_equivalent_warm_start_on_all_lists_and_preserved_moments(self):
        ids = {}
        for arm in ARMS:
            model, opt = warm_start(self.state, arm)
            self.assertGreater(parity(model, self.state)["positions"], 1000)
            if arm == "v1":
                continue
            ids[arm] = signature(model)
            for i, (name, _) in enumerate(self.source.named_parameters()):
                saved = self.state["optim"]["state"][i]
                target = opt.state[dict(model.named_parameters())[name]]
                for key, src in saved.items():
                    if model.compact and name == "global_state.0.weight" and src.ndim == 2:
                        src = src[:, compact.global_indices()-5120]
                    self.assertTrue(torch.equal(src, target[key]))
        self.assertEqual(len(set(ids.values())), len(ARMS)-1)

    def test_illegal_dropped_column_fails_migration(self):
        import copy
        state = copy.deepcopy(self.state)
        state["optim"]["state"][3]["exp_avg_sq"][0, 15] = 1
        with self.assertRaisesRegex(ValueError, "omitted"):
            warm_start(state, "compact")

    def test_identity_routing_and_mask(self):
        model = V2()
        with torch.no_grad():
            model.semantic.weight.fill_(.1)
            model.adapters.up.weight.uniform_(-.1, .1)
        indices = {}
        for i, rank in enumerate(RANKS):
            t = Table(4290+i, 0, rank, RANKS[(i+1) % 29])
            try:
                ids = torch.from_numpy(t.observe()[-82:]).long()
                legend = ids[-2].item()
                indices[rank] = int(model.adapters.route[legend])
                self.assertGreaterEqual(indices[rank], 0)
                self.assertTrue((model.embed_cards(ids)[ids == 0] == 0).all())
            finally:
                t.free()
        self.assertEqual(indices[1], indices[5])
        self.assertEqual(len(set(indices.values())), 28)
        state = torch.ones(3, 96)
        kenn = CARD_NAMES.index("Kennen, Heart of the Tempest")
        model.specialize(state, torch.full((3,), kenn)).sum().backward()
        for weight in (model.adapters.up.weight, model.adapters.down.weight):
            rows = weight.grad.abs().sum(1).nonzero().flatten()
            self.assertEqual(rows.tolist(), [indices[1]])

    def test_learning_and_mixed_formats(self):
        model, opt = warm_start(self.state, "v2")
        specs = ppo.schedule(47200, 5)
        rng = np.random.default_rng(1953)
        wins, rows, _ = ppo.play(specs, model, rng)
        self.assertEqual(rows[0][1].size, 7926)
        self.assertEqual(len(wins), 5)
        stats = ppo.update(model, opt, rows)
        self.assertTrue(np.isfinite(list(stats.values())).all())
        for weight in (model.semantic.weight, model.adapters.up.weight):
            self.assertGreater(int(weight.count_nonzero()), 0)
        wins, rows, _ = ppo.play(specs, model, rng, self.source, [0, 1, 1, 0, 0])
        self.assertEqual(len(wins), 5)
        self.assertEqual(rows, [])

    @torch.no_grad()
    def test_hidden_resampling_with_active_adapters_and_knowledge(self):
        model = V2()
        model.semantic.weight.uniform_(-.1, .1)
        model.adapters.up.weight.uniform_(-.1, .1)
        rng = np.random.default_rng(556)
        originals, samples, menus = [], [], []
        for j, rank in enumerate(RANKS):
            t = Table(11001+j, j % 2, rank, RANKS[j-1])
            try:
                for i in range(48):
                    menu = t.decision()
                    if not menu:
                        break
                    if i % 8 == 0:
                        original = t.observe()
                        clone = n._clone(t.g)
                        try:
                            self.assertEqual(n._transition(clone, t.seat, 8107+i+j, True), 0)
                            sampled = np.empty_like(original)
                            self.assertTrue(_actor(clone, sampled.ctypes.data, sampled.size))
                            count = n._legal(clone, t.buffer, n.NUM_ACTIONS, True)
                            self.assertEqual(menu, t.buffer[:count])
                        finally:
                            n._free(clone)
                        originals.append(original)
                        samples.append(sampled)
                        menus.append(menu)
                    t.step(int(rng.choice(menu)))
            finally:
                t.free()
        mask = ppo.pack(menus)
        def predict(rows):
            packed = model.pack_rows(np.stack(rows))
            return model(torch.from_numpy(packed), mask)

        for left, right in zip(predict(originals), predict(samples)):
            self.assertTrue(torch.equal(left, right))

    def test_layout_signature_tracks_static_inputs_only(self):
        model = V2()
        before = signature(model)
        with torch.no_grad():
            model.semantic.weight.fill_(.1)
        self.assertEqual(before, signature(model))
        model.facts[1, 0] += 1
        self.assertNotEqual(before, signature(model))

    def test_pairing(self):
        p = panel(1301)
        self.assertEqual(len(p), 812)
        self.assertEqual(len(set(k[0] for k in p)), 812)
        self.assertEqual({k[1:] for k in p}, {(f, a, b) for f in (0, 1)
                          for a, b in itertools.combinations(RANKS, 2)})

    def test_confirmation_plan_runs_only_paired_models(self):
        seeds = [15371, 461782, 1057864]
        with (tempfile.TemporaryDirectory() as root,
              patch.object(bench_v2, "ProcessPoolExecutor") as pool,
              patch.object(bench_v2, "as_completed", return_value=[]),
              patch("sys.argv", ["bench", root, "--paired-seeds", *map(str, seeds),
                                 "--seconds", "3600"])):
            (Path(root)/"source.pt").write_bytes(b"trial")
            bench_v2.main()
            jobs = pool.return_value.__enter__.return_value.submit.call_args_list
            observed = [(call.args[0], *call.args[1][1:]) for call in jobs]
            expected = []
            for seed in seeds:
                for arm in ("v1", "compact_cards"):
                    self.assertFalse(ARMS[arm][2])
                    expected += [(bench_v2.train, arm, seed, 3600, 1),
                                 (bench_v2.evaluate, arm, seed, "start", 1)]
                expected.append((bench_v2.evaluate, "compact_cards", seed, "v1", 1))
            self.assertCountEqual(observed, expected)

    def test_separate_conversion_and_resume(self):
        with tempfile.TemporaryDirectory() as d, patch.object(ppo, "evaluate") as ev:
            ev.return_value = {k: {"win_rate": .5} for k in ("random", "previous")}
            d = Path(d)
            args = Namespace(run=d/"base", games=2, architecture="v1", interval=2,
                             threads=1, seed=65, fuzz=False, batch=2, from_v1=None)
            ppo.train(args)
            args.from_v1 = args.run/"latest.pt"
            original = args.from_v1.read_bytes()
            args.architecture = "v2"
            args.games = 4
            args.run = d/"v2"
            ppo.train(args)
            self.assertEqual(args.from_v1.read_bytes(), original)
            with self.assertRaises(ValueError):
                ppo.train(args)
            args.from_v1 = None
            ev.reset_mock()
            ppo.train(args)
            ev.assert_not_called()
            self.assertEqual(json.loads((args.run/"progress.json").read_text())["games"], 4)
            args.architecture = "cards"
            with self.assertRaises(RuntimeError):
                ppo.train(args)


if __name__ == "__main__":
    unittest.main()
