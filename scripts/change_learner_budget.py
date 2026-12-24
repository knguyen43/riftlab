"""Finish the current iteration, apply the smaller batch, and resume headlessly."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.farm_io import atomic_json
from scripts.train_headless import run_lock
from scripts.learner_campaign import trainer_running, start_logged
from scripts.learner_budget import configure

STOP_PREFIX = 'Apply 32-game self-play budget after this committed iteration'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, default=ROOT/'runs/irelia-learner-020')
    parser.add_argument('--workers', type=int, default=16)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error('Workers must be positive')
    run = args.run.resolve()
    out = run/'budget-change'
    with run_lock(out):
        def status(phase, **details):
            value = {'phase': phase, 'at': datetime.now(timezone.utc).isoformat(), **details}
            atomic_json(out/'status.json', value)
            print(json.dumps(value), flush=True)

        def cancelled():
            if (out/'CANCEL').exists() or (out/'NO_RESUME').exists():
                raise KeyboardInterrupt('Budget change paused by user')

        try:
            cancelled()
            config = json.loads((run/'config.json').read_text())
            if 'learner_budget_continuation' in config['initialization'] and trainer_running(run):
                status('complete', already_running=True)
                return
            if trainer_running(run):
                marker = run/'STOP'
                if marker.exists() and not marker.read_text().startswith(STOP_PREFIX):
                    raise RuntimeError('An existing manual stop must be honored first')
                if not marker.exists():
                    with marker.open('x') as stream:
                        stream.write(STOP_PREFIX)
                status('waiting_for_boundary', games=32, fresh_validation_games=6)
                while trainer_running(run):
                    cancelled()
                    time.sleep(5)
            cancelled()
            settings = configure(run, games=32, validation_games=6)
            cancelled()
            marker = run/'STOP'
            if marker.exists():
                if not marker.read_text().startswith(STOP_PREFIX):
                    raise RuntimeError('Another stop request arrived; leaving the configured run paused')
                marker.unlink()
            process, receipt = start_logged('train_learner_budget.py',
                ['--run', run, '--workers', args.workers], run, 'trainer.budget')
            atomic_json(out/'trainer.json', receipt)
            latest = json.loads((run/'summary.json').read_text())['latest_iteration']
            path = run/'resume-latest.json'
            previous = json.loads(path.read_text()) if path.exists() else {}
            previous.update(at=datetime.now(timezone.utc).isoformat(), trainer_pid=process.pid,
                resumed_from_checkpoint=latest, selfplay_games=32, fresh_validation_games=6,
                selfplay_workers=args.workers, training_launcher='scripts/train_learner_budget.py')
            previous.setdefault('logs', {}).update(trainer_stdout=receipt['stdout'], trainer_stderr=receipt['stderr'])
            atomic_json(path, previous)
            for _ in range(15):
                cancelled()
                if process.poll() is not None:
                    raise RuntimeError(f'Trainer exited {process.returncode}; see {receipt["stderr"]}')
                if trainer_running(run):
                    status('complete', checkpoint=latest, settings=settings, trainer=receipt)
                    return
                time.sleep(2)
            raise RuntimeError('Trainer startup not confirmed; inspect logs before retrying')
        except KeyboardInterrupt as error:
            status('cancelled', error=str(error))
        except BaseException as error:
            status('failed', error=str(error))
            raise


if __name__ == '__main__':
    main()
