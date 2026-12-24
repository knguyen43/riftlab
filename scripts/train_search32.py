"""Continuous 32-simulation self-play with a separate 32-simulation Elo pool."""
import multiprocessing
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    from scripts.train_matchplay import main as train
    from scripts.search_budget import initialize
    return train(run_name='irelia-search32-017',source_name='irelia-noise-016',initialize_run=initialize,
        ready_name='search32-ready.json',require_hard_value=True,noise_fraction=.1,
        default_workers=12,promotion_simulations=32)


if __name__=='__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
