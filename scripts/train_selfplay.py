"""Continuous 128-game self-play batches with small independent Elo screens."""
import argparse
import json
import multiprocessing
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from scripts.selfplay_budget import initialize, scheduled_holdouts
    from scripts.train_matchplay import main as train
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--run', type=Path, default=ROOT / 'runs/irelia-selfplay-018')
    parser.add_argument('--fork-from', type=Path, default=ROOT / 'runs/irelia-search32-017')
    args, _ = parser.parse_known_args()
    if '--help' in sys.argv or '-h' in sys.argv:
        return train(run_name='irelia-selfplay-018', source_name='irelia-search32-017',
                     default_workers=16, promotion_simulations=32)
    try:
        if not (args.run / 'config.json').exists():
            initialize(args.fork_from, args.run)
        if not (args.run / 'selfplay-ready.json').exists():
            raise ValueError('Self-play budget migration did not finish')
        config = json.loads((args.run / 'config.json').read_text())
        with scheduled_holdouts(config):
            return train(run_name='irelia-selfplay-018', source_name='irelia-search32-017',
                         initialize_run=initialize, ready_name='selfplay-ready.json',
                         require_hard_value=True, noise_fraction=.1,
                         default_workers=16, promotion_simulations=32)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f'Self-play trainer stopped: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
