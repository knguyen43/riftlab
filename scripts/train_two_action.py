"""Self-play with 16 simulations at binary roots and the existing evaluation schedule."""
import hashlib
import json
from functools import partial
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import train_fourth
from scripts.clone_pool import ClonePool
from scripts.elo_ladder import file_sha
from scripts.farm_io import atomic_json
from scripts.train_headless import run_lock
from scripts.train_observation import verified_archive
from scripts.train_rune_scan import initialize_actor
from scripts.two_action_budget import search_with_budget

POLICY = "forced=0,two_action_groups=16,other=32"
fourth_pool = train_fourth.selected_pool


def initialize_budget(*args):
    from riftbound_zero import train
    initialize_actor(*args)
    train.search = partial(search_with_budget, train.search, adaptive=True)


class BudgetPool(ClonePool):
    def jobs(self, *args, **kwargs):
        jobs = super().jobs(*args, **kwargs)
        for job in jobs:
            job['job_id'] = hashlib.sha256((job['job_id'] + POLICY).encode()).hexdigest()
        if jobs:
            self.actor_metadata['search_budget'] = POLICY
        return jobs


def configure(run):
    run = Path(run).resolve()
    evidence = ROOT/'research/two-action-16-vs-32/result.json'
    with run_lock(run.parent/('.'+run.name+'-launcher')), run_lock(run):
        summary = json.loads((run/'summary.json').read_text())
        report = json.loads(evidence.read_text())
        sources = [Path(__file__), ROOT/'scripts/two_action_budget.py']
        if (summary['status'] != 'complete' or report['budget_source_sha256'] != file_sha(sources[1])
                or report['config_sha256'] != file_sha(run/'config.json')):
            raise ValueError('Checkpoint or tested budget identity differs')
        archive = run/'runtime-upgrade'/f"two-action-{summary['latest_iteration']}"
        archive.mkdir(parents=True, exist_ok=True)
        for path in [*sources, evidence]:
            verified_archive(path, archive/path.name)
        atomic_json(run/'two-action-ready.json', dict(boundary=summary['latest_iteration'], policy=POLICY,
            decision='User selected adaptive self-play after the paired strength test',
            parent=file_sha(run/'quick-fourth-ready.json'), files={p.name:file_sha(p) for p in [*sources,evidence]}))


def selected_pool(profile, actor, workers, threads, execution, base, settings, run, *, noise_fraction):
    marker = json.loads((run/'two-action-ready.json').read_text())
    archive = run/'runtime-upgrade'/f"two-action-{marker['boundary']}"
    files = [Path(__file__), ROOT/'scripts/two_action_budget.py', archive/'result.json']
    if (marker['policy'] != POLICY or marker['parent'] != file_sha(run/'quick-fourth-ready.json')
            or any(marker['files'][p.name] != file_sha(p) for p in files)):
        raise ValueError('Adaptive self-play runtime differs from the saved configuration')
    print('Self-play search budget: ' + POLICY, flush=True)
    with patch('scripts.train_rune_scan.initialize_actor', initialize_budget), patch('scripts.clone_pool.ClonePool', BudgetPool):
        return fourth_pool(profile, actor, workers, threads, execution, base, settings, run, noise_fraction=noise_fraction)


if __name__ == '__main__':
    with patch.object(train_fourth, 'selected_pool', selected_pool):
        raise SystemExit(train_fourth.main())
