"""Persistent ratings, exclusions, provenance separation and interrupted-batch recovery."""
from concurrent.futures import Future
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.elo_ladder import Ladder, file_sha, ladder_lock, read_ladder, compatible_evaluator_source
from scripts.track_elo import make_batch, run_batch, select_iterations


def pair(seed, scores=(1, 0), statuses=("completed", "completed"), label="random"):
    return {"seed": seed, "pair": 0, "opponent": label, "games": [
        {"seed": seed, "network_seat": seat, "status": statuses[seat], "trace": [],
         "outcome": ([scores[seat], 1-scores[seat]] if seat == 0 else [1-scores[seat], scores[seat]])
                    if statuses[seat] == "completed" else None} for seat in (0, 1)]}


class EloTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name)
        (self.run / "models").mkdir()
        self.infos = {}
        for iteration in (1, 2, 3):
            path = self.run / "models" / f"iter_{iteration:04d}.pt"
            path.write_bytes(f"immutable fixture {iteration}".encode())
            self.infos[iteration] = {"iteration": iteration, "path": str(path), "sha256": file_sha(path),
                "provenance": {"engine_version": "fixture", "game_config": {"max_turns": 200}}}
        self.ladder = Ladder(self.run, self.infos[1])

    def test_gregg_fit_matches_expected_log_odds_and_selects_best_without_touching_numbered_models(self):
        original = {i: file_sha(info["path"]) for i, info in self.infos.items()}
        for i in range(16):
            self.ladder.add_pair(pair(i, (1, 0)), self.infos[1], None)
            self.ladder.add_pair(pair(100+i, (1, 1) if i < 8 else (1, 0)), self.infos[2], None)
        data = self.ladder.publish()
        self.assertEqual(data["ratings"]["random"]["elo"], 1000)
        self.assertAlmostEqual(data["ratings"]["iter_0001"]["elo"], 1000, delta=1)
        self.assertAlmostEqual(data["ratings"]["iter_0002"]["elo"], 1190.8, delta=2)
        self.assertEqual(data["best"]["iteration"], 2)
        self.assertEqual(data["total_games"], 64)
        self.assertEqual(file_sha(self.run / "models/best.pt"), self.infos[2]["sha256"])
        self.assertEqual(original, {i: file_sha(info["path"]) for i, info in self.infos.items()})
        self.assertEqual(read_ladder(self.run)["best"], data["best"])

    def test_pair_import_is_idempotent_including_reversed_candidate_orientation(self):
        self.ladder.add_pair(pair(10, (1, 1)), self.infos[2], self.infos[1])
        self.assertFalse(self.ladder.add_pair(pair(10, (0, 0)), self.infos[1], self.infos[2]))
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.ladder.add_pair(pair(10, (1, 0)), self.infos[2], self.infos[1])
        self.ladder.publish()
        again = Ladder(self.run, self.infos[1])
        self.assertFalse(again.add_pair(pair(10, (1, 1)), self.infos[2], self.infos[1]))
        self.assertEqual(len(again.state["matches"]), 1)

    def test_incomplete_pairs_and_unanchored_models_never_become_best(self):
        for i in range(16):
            self.ladder.add_pair(pair(i, (1, 1)), self.infos[2], self.infos[1])
        self.ladder.add_pair(pair(100, statuses=("completed", "truncated")), self.infos[2], None)
        data = self.ladder.publish()
        self.assertIsNone(data["best"])
        self.assertEqual(data["ratings"], {})
        self.assertEqual(data["excluded_pairs"], 1)
        self.ladder.add_pair(pair(101), self.infos[1], None)
        data = self.ladder.publish()
        self.assertEqual(data["total_games"], 34)
        self.assertEqual(data["best"]["iteration"], 2)

    def test_different_search_or_engine_gets_another_pool_and_replaced_models_are_rejected(self):
        self.assertNotEqual(self.ladder.pool, Ladder(self.run, self.infos[1], simulations=32).pool)
        changed = copy.deepcopy(self.infos[1]); changed["provenance"]["engine_version"] = "other"
        self.assertNotEqual(self.ladder.pool, Ladder(self.run, changed).pool)
        with self.assertRaisesRegex(ValueError, "Cannot mix"):
            self.ladder.register(changed)
        changed = copy.deepcopy(self.infos[1]); changed["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "changed"):
            self.ladder.register(changed)

    def test_small_samples_do_not_promote_and_anchor_connected_ratings_refit(self):
        for i in range(15):
            self.ladder.add_pair(pair(i, (1, 1)), self.infos[1], None)
        self.assertIsNone(self.ladder.publish()["best"])
        self.ladder.add_pair(pair(15), self.infos[1], None)
        self.assertEqual(self.ladder.publish()["best"]["iteration"], 1)

    def test_batch_resume_only_submits_missing_pairs_and_does_not_double_count(self):
        plan = make_batch(self.ladder, self.infos[2], [self.infos[1]], 2)
        first = plan["jobs"][0]
        self.ladder.add_pair(pair(first["seed"]), first["candidate"], first["opponent"])
        self.ladder.save()
        recovered = Ladder(self.run, self.infos[2])
        self.assertEqual(recovered.state["pending_batch"], plan["id"])
        submitted = []

        class ImmediatePool:
            def __init__(self, *args, **kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def submit(self, fn, job):
                submitted.append(job)
                future = Future()
                future.set_result(pair(job["seed"], label=job["label"]))
                return future

        def load(path):
            return next(info for info in self.infos.values() if info["path"] == str(path))

        with patch("scripts.track_elo.ProcessPoolExecutor", ImmediatePool), patch("scripts.track_elo.input_model", side_effect=load), \
                patch("scripts.track_elo.assert_current_source"):
            run_batch(recovered, plan, 1)
            run_batch(recovered, plan, 1)
        self.assertEqual(len(submitted), 3)
        data = recovered.publish()
        self.assertEqual(data["total_games"], 8)
        self.assertIsNone(recovered.state["pending_batch"])
        self.assertEqual(recovered.state["last_evaluated_iteration"], 2)

    def test_watcher_history_offsets_best_deduplication_and_manual_selection(self):
        available = set(range(1, 101))
        self.assertEqual(select_iterations(100, 16, [1,2,4], available, 84), [84,68,36])
        self.assertEqual(select_iterations(100, 16, [1,2,4], available, 99), [99,84,68,36])
        self.assertEqual(select_iterations(1, 16, [1,2,4], available), [])
        self.assertEqual(select_iterations(100, 16, [1], available, 99, [1,2]), [1,2])

    def test_ladder_lock_excludes_a_second_tracker_but_not_the_trainer(self):
        from scripts.train_headless import run_lock
        with run_lock(self.run), ladder_lock(self.run):
            with self.assertRaisesRegex(RuntimeError, "Another Elo tracker"):
                with ladder_lock(self.run):
                    self.fail("Second tracker acquired the lock")

    def test_active_pool_path_cannot_escape_elo_directory(self):
        root = self.run / "elo"; root.mkdir(exist_ok=True)
        (root / "active.json").write_text(json.dumps({"pool":"../../models"}))
        self.assertIn("error", read_ladder(self.run))

    def test_archived_evaluation_import_requires_matching_hash_and_unchanged_play_behavior(self):
        root=self.run/'archive-test';scripts=root/'scripts';scripts.mkdir(parents=True)
        current=scripts/'evaluate_strength.py'
        before='def initialize(x): pass\ndef evaluator(x): return x\ndef play_pair(x): return x\n'
        current.write_text(before)
        archived=root/'research/elo/sources';archived.mkdir(parents=True)
        source_sha=file_sha(current);(archived/(source_sha+'.py')).write_text(before)
        current.write_text(before+'def input_model(x): return x\n')
        with patch('scripts.elo_ladder.__file__',str(scripts/'elo_ladder.py')):
            self.assertTrue(compatible_evaluator_source(source_sha))
            current.write_text(before.replace('def play_pair(x): return x','def play_pair(x): return None'))
            self.assertFalse(compatible_evaluator_source(source_sha))
            self.assertFalse(compatible_evaluator_source('../escape'))
            self.assertFalse(compatible_evaluator_source('0'*64))

    def test_switching_search_pools_preserves_previous_pool_best_and_clears_the_active_alias(self):
        for i in range(16):
            self.ladder.add_pair(pair(i), self.infos[1], None)
        self.ladder.publish()
        old_best = self.ladder.folder / "best.pt"
        self.assertEqual(file_sha(old_best), self.infos[1]["sha256"])
        other = Ladder(self.run, self.infos[1], simulations=32)
        self.assertIsNone(other.publish()["best"])
        self.assertFalse((self.run / "models/best.pt").exists())
        self.assertEqual(file_sha(old_best), self.infos[1]["sha256"])
        self.assertEqual(read_ladder(self.run)["pool"], other.pool)


if __name__ == "__main__":
    unittest.main()
