import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).parent))
from riftbound_zero import game as real_engine
from riftbound_zero.network import Evaluator, load_checkpoint, make_network, save_checkpoint
from riftbound_zero.train import TrainingConfig, episode, _atomic_json, provenance_for as reference_provenance
from riftbound_zero.server import ModelStore
from riftlab_farm.pool import SelfPlayPool, file_hash, validate_result
from riftlab_farm.provenance import provenance_for
from riftlab_farm.train import train_run

fixture = importlib.import_module("farm_fixture")


class LocalFarmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        torch.use_deterministic_algorithms(True)

    def config(self, **kwargs):
        values = dict(iterations=1, games=2, simulations=2, evaluate_games=2, evaluate_previous_games=2,
                      evaluate_simulations=2, max_decisions=20, train_steps=2, hidden=8, blocks=0,
                      batch_size=4, seed=19, time_limit=120, temperature_decisions=1600)
        return TrainingConfig(**{**values, **kwargs})

    def same_result(self, a, b):
        for key in ("seed", "status", "decisions", "outcome", "trace", "termination_reason"):
            self.assertEqual(a[key], b[key], key)
        self.assertEqual(len(a["samples"]), len(b["samples"]))
        for left, right in zip(a["samples"], b["samples"]):
            self.assertEqual(left["player"], right["player"])
            self.assertEqual(tuple(left["legal"]), tuple(right["legal"]))
            for key in ("x", "policy", "value"):
                np.testing.assert_array_equal(left[key], right[key])

    def test_real_irelia_workers_match_reference_search_and_training_rows(self):
        cfg = self.config(max_decisions=1600)
        config = {"record_trace": False, "max_turns": 200}
        model = make_network(hidden=8, blocks=0, seed=cfg.seed)
        expected = [episode(real_engine.Game, Evaluator(model), seed=cfg.seed+1_000_000+i,
                            simulations=cfg.simulations, max_decisions=cfg.max_decisions,
                            temperature_decisions=cfg.temperature_decisions, game_config=config) for i in range(2)]
        with tempfile.TemporaryDirectory() as tmp, SelfPlayPool(2) as pool:
            jobs = pool.jobs(tmp, model, cfg, real_engine.__name__, config, provenance_for(real_engine, config), 1, None)
            actual = list(pool.collect(jobs))
            self.assertEqual(pool.stats["submitted_games"], 2)
            for a,b in zip(expected, actual):
                self.assertEqual(b["status"], "completed")
                self.same_result(a,b)

    def test_cached_games_resume_and_hash_or_legal_replay_tampering_is_rejected(self):
        model, cfg = make_network(hidden=8, blocks=0), self.config()
        with tempfile.TemporaryDirectory() as tmp, SelfPlayPool(2) as pool:
            jobs = pool.jobs(tmp, model, cfg, fixture.__name__, {}, provenance_for(fixture, {}), 1, None)
            first = list(pool.collect(jobs))
            again = list(pool.collect(jobs))
            self.assertEqual(pool.stats["cached_games"], 2)
            self.assertEqual(pool.stats["submitted_games"], 0)
            self.same_result(first[0], again[0])
            folder = Path(jobs[0]["folder"])
            record = json.loads((folder / "record.json").read_text())
            record["trace"][0]["action"] = 2047
            _atomic_json(folder / "record.json", record)
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                validate_result(jobs[0])
            manifest = json.loads((folder / "result.json").read_text())
            manifest["record_sha256"] = file_hash(folder / "record.json")
            _atomic_json(folder / "result.json", manifest)
            with self.assertRaisesRegex(ValueError, "illegal action"):
                validate_result(jobs[0])

    def test_truncated_games_have_no_targets_and_are_retried(self):
        model, cfg = make_network(hidden=8, blocks=0), self.config(max_decisions=1)
        with tempfile.TemporaryDirectory() as tmp, SelfPlayPool(2) as pool:
            jobs = pool.jobs(tmp, model, cfg, fixture.__name__, {}, provenance_for(fixture, {}), 1, None)
            for result in pool.collect(jobs):
                self.assertEqual(result["status"], "truncated")
                self.assertEqual(result["samples"], [])
                self.assertIsNone(result["outcome"])
            list(pool.collect(jobs))
            self.assertEqual(pool.stats["cached_games"], 0)
            self.assertEqual(pool.stats["submitted_games"], 2)
            with patch.object(pool.executor, "submit", side_effect=RuntimeError("test retry launch failure")):
                with self.assertRaisesRegex(RuntimeError, "retry launch"):
                    list(pool.collect(jobs))
            self.assertFalse((Path(jobs[0]["folder"])/"result.json").exists())

    def test_optimizer_and_resume_are_independent_of_worker_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            left, right = Path(tmp)/"one", Path(tmp)/"two"
            with SelfPlayPool(1) as pool:
                train_run(left, self.config(iterations=2), engine_module=fixture, pool=pool, progress=lambda *a,**k:None)
            with SelfPlayPool(2) as pool:
                train_run(right, self.config(), engine_module=fixture, pool=pool, progress=lambda *a,**k:None)
                summary = train_run(right, self.config(iterations=2), engine_module=fixture, pool=pool, progress=lambda *a,**k:None)
            self.assertEqual(summary["latest_iteration"], 2)
            self.assertFalse((right/"farm/iter_0002/input.pt").exists())
            self.assertFalse(list((right/"farm/iter_0002").glob("job_*/samples.npz")))
            for i in (1,2):
                _, a = load_checkpoint(left/"models"/f"iter_{i:04d}.pt")
                _, b = load_checkpoint(right/"models"/f"iter_{i:04d}.pt")
                for key in a["state_dict"]:
                    torch.testing.assert_close(a["state_dict"][key], b["state_dict"][key], rtol=0, atol=0)
                for key in a["optimizer"]["state"]:
                    for name in a["optimizer"]["state"][key]:
                        torch.testing.assert_close(a["optimizer"]["state"][key][name], b["optimizer"]["state"][key][name], rtol=0, atol=0)
                torch.testing.assert_close(a["rng_state"]["torch"], b["rng_state"]["torch"], rtol=0, atol=0)
                self.assertEqual(a["rng_state"]["numpy"], b["rng_state"]["numpy"])

    def test_worker_crash_fails_without_committing_a_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(Exception):
                train_run(tmp, self.config(), engine_module=fixture, game_config={"crash":True}, workers=2, progress=lambda *a,**k:None)
            summary = json.loads((Path(tmp)/"summary.json").read_text())
            self.assertEqual(summary["status"], "failed")
            self.assertEqual(summary["latest_iteration"], 0)
            self.assertEqual(list((Path(tmp)/"models").glob("*.pt")), [])

    def test_changed_execution_source_is_rejected_before_a_worker_accepts_it(self):
        model, cfg = make_network(hidden=8, blocks=0), self.config()
        wrong = provenance_for(fixture, {})
        wrong["farm"]["source_sha256"] = "changed"
        with tempfile.TemporaryDirectory() as tmp, SelfPlayPool(1) as pool:
            jobs = pool.jobs(tmp, model, cfg, fixture.__name__, {}, wrong, 1, None)
            with self.assertRaisesRegex(ValueError, "provenance differs"):
                list(pool.collect(jobs))

    def test_interrupt_preserves_completed_jobs_and_resume_reuses_them(self):
        def interrupt(*args, **kwargs):
            if args and '"completed_jobs"' in args[0]:
                raise KeyboardInterrupt()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(KeyboardInterrupt):
                train_run(tmp, self.config(), engine_module=fixture, workers=2, progress=interrupt)
            saved = json.loads((Path(tmp)/"summary.json").read_text())
            self.assertEqual(saved["status"], "interrupted")
            self.assertEqual(saved["latest_iteration"], 0)
            result = train_run(tmp, self.config(), engine_module=fixture, workers=2, progress=lambda *a,**k:None)
            self.assertEqual(result["status"], "complete")
            self.assertGreaterEqual(result["metrics"][0]["selfplay"]["pool"]["cached_games"], 1)

    def test_model_store_accepts_reference_and_farm_and_rejects_changed_farm(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for prov in (reference_provenance(real_engine, {}), provenance_for(real_engine, {})):
                save_checkpoint(path/"models/iter_0001.pt", make_network(hidden=8, blocks=0), provenance=prov, iteration=1)
                saved = {"provenance": prov, "latest_checkpoint": "models/iter_0001.pt", "latest_iteration": 1, "status": "complete"}
                _atomic_json(path/"summary.json", saved)
                _, model = ModelStore(path).get()
                self.assertEqual(model["iteration"], 1)
            saved["provenance"]["farm"]["source_sha256"] = "changed"
            save_checkpoint(path/"models/iter_0001.pt", make_network(hidden=8, blocks=0), provenance=saved["provenance"], iteration=1)
            _atomic_json(path/"summary.json", saved)
            with self.assertRaisesRegex(ValueError, "fingerprint differs"):
                ModelStore(path).get()

    def test_compatible_initialization_copies_weights_without_optimizer_or_old_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp)/"source.pt", Path(tmp)/"target"
            original = make_network(hidden=8, blocks=0, seed=67)
            save_checkpoint(source, original, provenance=reference_provenance(fixture, {}), iteration=9)
            result = train_run(target, self.config(max_decisions=1), engine_module=fixture, workers=2,
                               init_from=source, progress=lambda *a,**k:None)
            self.assertEqual(result["status"], "no_completed_games")
            self.assertEqual(result["initialization"]["optimizer"], "fresh")
            self.assertEqual(result["initialization"]["replay"], "empty")
            copied, _ = load_checkpoint(target/"farm/iter_0001/input.pt")
            for key, value in original.state_dict().items():
                torch.testing.assert_close(value, copied.state_dict()[key], rtol=0, atol=0)


if __name__ == "__main__":
    unittest.main()
