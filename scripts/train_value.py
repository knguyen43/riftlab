"""Continuous hard-outcome value training with unchanged self-play exploration."""
import multiprocessing
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    from scripts.train_matchplay import main as train
    from scripts.value_objective import initialize
    return train(run_name='irelia-value-015',source_name='irelia-matchplay-014',
        initialize_run=initialize,ready_name='value-ready.json',require_hard_value=True)


if __name__=='__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
