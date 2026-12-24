"""Continuous hard-value training with10% exploratory self-play root noise."""
import multiprocessing
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    from scripts.train_matchplay import main as train
    from scripts.noise_continuation import initialize
    return train(run_name='irelia-noise-016',source_name='irelia-value-015',
        initialize_run=initialize,ready_name='noise-ready.json',require_hard_value=True,noise_fraction=.1)


if __name__=='__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
