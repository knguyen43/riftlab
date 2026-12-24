"""Train the Irelia mirror with persistent local CPU self-play workers."""
import argparse
from contextlib import ExitStack
import json
import multiprocessing
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from riftbound_zero.train import TrainingConfig
    from riftlab_farm.pool import SelfPlayPool
    from riftlab_farm.train import train_run
    from scripts.train_headless import run_lock
    from scripts.report_training import report

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=ROOT / "runs/irelia-farm-006")
    parser.add_argument("--workers", type=int, default=min(2, os.cpu_count() or 1), help="Parallel game processes (default: up to 2)")
    parser.add_argument("--iterations", type=int, help="Desired total; omit to train until Ctrl+C")
    parser.add_argument("--init-from", type=Path, help="Compatible run directory or checkpoint; weights only, fresh optimizer/replay")
    parser.add_argument("--remote-port", type=int, help="Enable a remote coordinator on this port (for example 5176)")
    parser.add_argument("--remote-host", default="127.0.0.1", help="Use 0.0.0.0 to accept trusted LAN PCs")
    parser.add_argument("--token-file", type=Path, help="Shared token file; default is RUN/farm/token.txt")
    parser.add_argument("--lease-seconds", type=float, default=90, help="Disconnected remote jobs become available again after this interval")
    # Overrides apply only to a new run. Resume preserves the recorded algorithm.
    for name in ("games", "simulations", "evaluate_games", "evaluate_previous_games", "evaluate_simulations",
                 "max_decisions", "train_steps", "batch_size", "hidden", "blocks", "seed", "torch_threads"):
        parser.add_argument("--" + name.replace("_", "-"), type=int)
    args = parser.parse_args()
    if args.workers < (0 if args.remote_port is not None else 1) or (args.iterations is not None and args.iterations < 1):
        parser.error("workers must be positive (zero is allowed with --remote-port); iterations must be positive")
    if args.remote_port is not None and not 0 <= args.remote_port <= 65535:
        parser.error("remote-port must be between 0 and 65535")
    run = args.run.resolve()
    overrides = {name: getattr(args, name) for name in ("games", "simulations", "evaluate_games", "evaluate_previous_games",
                 "evaluate_simulations", "max_decisions", "train_steps", "batch_size", "hidden", "blocks", "seed", "torch_threads")
                 if getattr(args, name) is not None}
    default = dict(games=16, simulations=16, evaluate_games=8, evaluate_previous_games=4, evaluate_simulations=16,
                   max_decisions=1600, temperature_decisions=1600, train_steps=128, hidden=64, blocks=2, seed=230, torch_threads=1)
    try:
        with run_lock(run):
            from scripts.farm_io import install
            install(run)
            config_path, summary_path = run / "config.json", run / "summary.json"
            if summary_path.exists() and json.loads(summary_path.read_text(encoding="utf-8")).get("validation_status") == "superseded":
                raise ValueError("This run uses superseded rules. Choose a fresh --run; do not reuse its weights or replay data.")
            if config_path.exists():
                saved = json.loads(config_path.read_text(encoding="utf-8"))
                if "farm" not in saved["provenance"]:
                    raise ValueError("This directory is a reference run. Use a new --run and optionally --init-from it.")
                settings = saved["training"]
                if any(settings[k] != value for k, value in overrides.items()):
                    raise ValueError("Cannot change saved training settings on resume; choose a new run")
            else:
                settings = {**TrainingConfig().identity(), **default, **overrides}
            cfg = TrainingConfig(**settings, iterations=1, time_limit=sys.float_info.max)
            cfg.validate()
            print(f"Local farm: {run}\n{args.workers} game workers; {cfg.torch_threads} PyTorch thread(s) per worker.", flush=True)
            print("No wall-clock cutoff. Ctrl+C stops workers and preserves committed checkpoints and completed cached jobs.", flush=True)
            with ExitStack() as stack:
                broker = None
                if args.remote_port is not None:
                    from riftlab_farm.remote import Broker, Coordinator
                    broker = Broker(run/"farm/uploads", args.lease_seconds)
                    coordinator = stack.enter_context(Coordinator(broker, args.token_file or run/"farm/token.txt",
                                                                  args.remote_host, args.remote_port))
                    print(f"Coordinator listening on {args.remote_host}:{coordinator.server.server_port}; token file: {coordinator.token_file}", flush=True)
                    if args.workers == 0:
                        print("Remote-only self-play: waiting for compatible PCs to claim games.", flush=True)
                pool = stack.enter_context(SelfPlayPool(args.workers, cfg.torch_threads, broker=broker))
                while True:
                    # A detached local job can be stopped at a committed
                    # iteration boundary without killing its worker processes.
                    stop_path = run / "STOP"
                    if stop_path.exists():
                        stop_path.unlink()
                        print("Stop requested. Workers closed; committed checkpoints preserved.", flush=True)
                        return 0
                    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
                    latest = summary.get("latest_iteration", 0)
                    if args.iterations is not None and latest >= args.iterations:
                        print(f"Saved total {latest} reached.")
                        return 0
                    cfg.iterations = latest + 1
                    summary = train_run(run, cfg, workers=args.workers, pool=pool,
                                        game_config={"record_trace": False, "max_turns": 200}, init_from=args.init_from)
                    if summary["status"] != "complete":
                        raise RuntimeError(f"Trainer stopped with status {summary['status']}")
                    report(run)
    except KeyboardInterrupt:
        print("\nStopped. Saved checkpoints and completed worker jobs remain available.", flush=True)
        return 130
    except (ValueError, RuntimeError, OSError) as error:
        print(f"Farm stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
