"""Verify saved checkpoints and replay every recorded training target."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
import torch
from riftbound_zero import game as engine
from riftbound_zero.game import Game
from scripts.checkpoint_io import load_checkpoint
from riftbound_zero.train import provenance_for


def verify(run):
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    config = json.loads((run / "config.json").read_text(encoding="utf-8"))
    saved=summary["provenance"]
    factory=Game
    expected = provenance_for(engine, summary["provenance"]["game_config"])
    if "farm" in summary["provenance"]:
        from riftlab_farm.provenance import provenance_for as farm_provenance
        expected = farm_provenance(engine, summary["provenance"]["game_config"])
    if "acceleration" in summary["provenance"]:
        from riftlab_accel.runtime import provenance_for as accelerated_provenance
        expected = accelerated_provenance(engine, summary["provenance"]["game_config"],summary["provenance"]["acceleration"]["execution"])
    if "stability" in summary["provenance"]:
        from riftlab_stable.runtime import provenance_for as stable_provenance
        saved=summary["provenance"]
        expected=stable_provenance(engine,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"])
    if "adaptive" in saved:
        from riftlab_adaptive.runtime import provenance_for as adaptive_provenance
        expected=adaptive_provenance(engine,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
    if "canonical" in saved:
        from riftlab_canonical.runtime import provenance_for as canonical_provenance
        from riftlab_canonical.game import Game as CanonicalGame
        factory=CanonicalGame
        expected=canonical_provenance(engine,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
    if "selection" in saved:
        from riftlab_selection.runtime import provenance_for as selection_provenance
        expected=selection_provenance(engine,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
    if "fastplay" in saved:
        from riftlab_fastplay.runtime import provenance_for as fastplay_provenance
        expected=fastplay_provenance(engine,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
    if "selfplay_noise" in saved:
        from riftlab_noise.runtime import provenance_for as noise_provenance
        expected=noise_provenance(engine,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"],noise_fraction=saved["selfplay_noise"]["fraction"])
    assert expected == summary["provenance"], "Source no longer matches saved run"
    games = positions = 0
    for metric in summary["metrics"]:
        iteration = metric["iteration"]
        model, payload = load_checkpoint(run / "models" / f"iter_{iteration:04d}.pt", provenance=expected)
        assert payload["iteration"] == iteration
        optimizer = torch.optim.AdamW(model.parameters(), lr=config["training"]["learning_rate"])
        optimizer.load_state_dict(payload["optimizer"])
        offset=(summary.get("initialization") or {}).get("optimizer_steps",0)
        expected_steps=offset+sum(m["training"].get("accepted_steps",m["training"]["steps"]) for m in summary["metrics"] if m["iteration"]<=iteration)
        assert (not optimizer.state if expected_steps==0 else optimizer.state and all(int(v["step"])==expected_steps for v in optimizer.state.values())), "Optimizer step count mismatch"
        rng = payload["rng_state"]
        random.Random().setstate(rng["python"])
        np.random.default_rng().bit_generator.state = rng["numpy"]
        torch.Generator().set_state(rng["torch"])
        records = [json.loads(line) for line in (run / "records" / f"iter_{iteration:04d}.jsonl").read_text().splitlines()]
        with np.load(run / "data" / f"iter_{iteration:04d}.npz", allow_pickle=False) as data:
            assert json.loads(str(data["provenance"].item())) == expected
            x, offsets, actions = data["features"], data["offsets"], data["actions"]
            policy, value, players = data["policy"], data["value"], data["player"]
            assert np.isfinite(policy).all() and np.isfinite(value).all()
            row = 0
            for record in records:
                game = factory(record["seed"], expected["game_config"])
                complete = record["status"] == "completed"
                for step in record["trace"]:
                    assert not game.over and game.to_move == step["player"]
                    if complete:
                        np.testing.assert_array_equal(x[row], game.encode(game.to_move))
                        assert int(players[row]) == game.to_move
                        a, b = int(offsets[row]), int(offsets[row + 1])
                        assert actions[a:b].tolist() == game.legal()
                        assert (policy[a:b] >= 0).all() and abs(float(policy[a:b].sum()) - 1) < 1e-5
                        np.testing.assert_allclose(value[row], [record["outcome"][game.to_move], record["outcome"][1 - game.to_move]])
                        row += 1
                    assert list(game.step(step["action"])) == step["chance"], "Replay revelation differs"
                if complete:
                    assert game.over and not game.aborted
                    np.testing.assert_array_equal(game.result(), record["outcome"])
                    assert game.termination_reason == record["termination_reason"]
                    games += 1
            assert row == len(x) == metric["selfplay"]["new_samples"]
            positions += row
        print(f"Verified checkpoint {iteration}, optimizer/RNG state and {row:,} replayed targets.", flush=True)
    output = {"status": "passed", "at": datetime.now(timezone.utc).isoformat(),
            "checkpoints": len(summary["metrics"]), "replayed_games": games, "verified_positions": positions,
              "engine_source_sha256": expected["engine_source_sha256"],
              "training_source_sha256": expected["training_source_sha256"]}
    if "farm" in expected:
        output["farm_source_sha256"] = expected["farm"]["source_sha256"]
    (run / "verification.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=ROOT / "runs/irelia-cpu-003")
    torch.set_num_threads(1)
    verify(parser.parse_args().run.resolve())
