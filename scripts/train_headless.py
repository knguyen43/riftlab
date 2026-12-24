"""Continuous local training of the FAQ-audited mirror, without ChatGPT or a time cutoff."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@contextmanager
def run_lock(run):
    run.mkdir(parents=True, exist_ok=True)
    with (run / ".train.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise RuntimeError("Another headless trainer holds this run. Use its terminal or choose another --run directory.") from None
        else:
            import fcntl
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise RuntimeError("Another headless trainer holds this run.") from None
        try:
            yield
        finally:
            lock.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=ROOT / "runs/irelia-cpu-006")
    parser.add_argument("--iterations", type=int, help="Optional desired total; omit to keep training until Ctrl+C")
    args = parser.parse_args()
    if args.iterations is not None and args.iterations < 1:
        parser.error("--iterations must be positive")
    run = args.run.resolve()
    from riftbound_zero.train import TrainingConfig, train_run, _atomic_json
    from scripts.report_training import report
    try:
        with run_lock(run):
            print(f"Local self-play run: {run}", flush=True)
            print("No wall-clock cutoff. Omit --iterations for continuous training. Ctrl+C stops; saved checkpoints resume next time.", flush=True)
            while True:
                summary_path, config_path = run / "summary.json", run / "config.json"
                saved = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
                if saved.get("validation_status") == "superseded":
                    raise RuntimeError("This run uses superseded rules. Choose a fresh run directory for the audited engine.")
                latest = saved.get("latest_iteration", 0)
                if args.iterations is not None and latest >= args.iterations:
                    print(f"Already saved {latest} iterations; requested total reached.")
                    return 0
                if config_path.exists():
                    stored = json.loads(config_path.read_text(encoding="utf-8"))
                    settings = stored["training"]
                    module = stored["provenance"]["engine_module"]
                    game_config = stored["provenance"]["game_config"]
                else:
                    settings = {"games": 16, "simulations": 16, "evaluate_games": 8, "evaluate_previous_games": 4,
                                "evaluate_simulations": 16, "max_decisions": 1600, "temperature_decisions": 1600,
                                "train_steps": 128, "hidden": 64, "blocks": 2, "seed": 230, "torch_threads": 1}
                    module, game_config = "riftbound_zero.game", {"record_trace": False, "max_turns": 200}
                cfg = TrainingConfig(**settings, iterations=latest + 1, time_limit=sys.float_info.max)
                try:
                    summary = train_run(run, cfg, engine_module=module, game_config=game_config)
                except KeyboardInterrupt:
                    if summary_path.exists():
                        current = json.loads(summary_path.read_text(encoding="utf-8"))
                        if current["status"] == "running":
                            current["status"] = "interrupted"
                            _atomic_json(summary_path, current)
                        print(f"\nStopped. Checkpoint {current['latest_iteration']} remains saved.", flush=True)
                    return 130
                if summary["status"] != "complete":
                    raise RuntimeError(f"Trainer stopped with status {summary['status']}; inspect its saved summary.")
                report(run)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Training stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
