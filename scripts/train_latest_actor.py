"""Use the previous committed learner for production self-play."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import train_fourth
from scripts.elo_ladder import file_sha
from scripts.farm_io import atomic_json
from scripts.train_headless import run_lock
from scripts.train_observation import verified_archive

MARKER = 'latest-actor-ready.json'
fourth_pool = train_fourth.selected_pool


def configure(run):
    run = Path(run).resolve()
    with run_lock(run.parent/('.'+run.name+'-launcher')), run_lock(run):
        summary = json.loads((run/'summary.json').read_text())
        if summary['status'] != 'complete' or (run/'two-action-ready.json').exists():
            raise ValueError('Latest actor requires a committed uniform-32 boundary')
        boundary = summary['latest_iteration']
        checkpoint = run/f'models/iter_{boundary:04d}.pt'
        archive = run/'runtime-upgrade'/f'latest-actor-{boundary}'
        archive.mkdir(parents=True, exist_ok=True)
        source = Path(__file__)
        verified_archive(source, archive/source.name)
        atomic_json(run/MARKER, {'boundary':boundary, 'actor':'latest',
            'checkpoint_sha256':file_sha(checkpoint), 'source_sha256':file_sha(source),
            'parent_sha256':file_sha(run/'quick-fourth-ready.json')})


def selected_pool(profile, actor, workers, threads, execution, base, settings, run, *, noise_fraction):
    marker = json.loads((run/MARKER).read_text())
    if (marker['actor'] != 'latest' or marker['source_sha256'] != file_sha(__file__)
            or marker['parent_sha256'] != file_sha(run/'quick-fourth-ready.json')
            or (run/'two-action-ready.json').exists()):
        raise ValueError('Latest actor runtime does not match its saved configuration')
    print('Self-play actor: previous committed learner on both seats.', flush=True)
    return fourth_pool(profile, 'latest', workers, threads, execution, base, settings, run,
                       noise_fraction=noise_fraction)


if __name__ == '__main__':
    with patch.object(train_fourth, 'selected_pool', selected_pool):
        raise SystemExit(train_fourth.main())
