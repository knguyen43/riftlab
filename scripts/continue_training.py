"""Continue a compatible run while preserving every saved algorithm setting."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from riftbound_zero.train import TrainingConfig, train_run

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--run", type=Path, default=ROOT / "runs/irelia-cpu-003")
parser.add_argument("--iterations", type=int, required=True, help="Total desired iterations, including those already saved")
parser.add_argument("--time-limit", type=float, default=None, help="Optional maximum seconds; omit for no wall-clock cutoff")
args = parser.parse_args()
stored = json.loads((args.run / "config.json").read_text(encoding="utf-8"))
summary_file = args.run / "summary.json"
if summary_file.exists():
    saved = json.loads(summary_file.read_text(encoding="utf-8"))
    if saved.get("validation_status") == "superseded":
        raise SystemExit("This historical run was superseded by corrected rules. Start or continue the current run instead.")
    if args.iterations <= saved["latest_iteration"]:
        print(f"Already has {saved['latest_iteration']} iterations; no files changed.")
        raise SystemExit(0)
# Preserve the frozen trainer/checkpoint format while making the outer runner
# unlimited by default. Its finite-deadline API accepts the largest float.
limit = args.time_limit if args.time_limit is not None else sys.float_info.max
config = TrainingConfig(**stored["training"], iterations=args.iterations, time_limit=limit)
summary = train_run(args.run, config, engine_module=stored["provenance"]["engine_module"],
                    game_config=stored["provenance"]["game_config"])
raise SystemExit(0 if summary["status"] == "complete" else 2)
