"""Controlled full-farm crossover and differential rune-group audit."""
from collections import Counter
import copy
import json
import multiprocessing
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from riftlab_fastplay import choices, search
from scripts import benchmark_observation as crossover
from scripts import rune_scan
from scripts import observation_encoder
from scripts.clone_pool import memory_clone
from scripts.farm_io import atomic_json
from scripts.elo_ladder import file_sha

OUT = ROOT / 'research/rune-scan-controlled'
COUNTS = Counter()
GROUPS = choices.action_groups
AUDITING = False


def audited_scan(game, rune_ids):
    actual = rune_scan.scan(game, rune_ids)
    if actual != rune_scan.reference(game, rune_ids):
        raise ValueError('Referenced rune identities differ')
    COUNTS['reference_scans'] += 1
    return actual


def audited_groups(game):
    actual = GROUPS(game)
    with patch.object(choices, '_externally_referenced', rune_scan.reference):
        expected = GROUPS(game)
    if actual != expected:
        raise ValueError('Ordered rune action groups differ')
    if tuple(g[0] for g in actual) != tuple(g[0] for g in expected):
        raise ValueError('Rune action representatives differ')
    COUNTS['menus'] += 1
    COUNTS['groups'] += len(actual)
    COUNTS['representatives'] += len(expected)
    COUNTS['merged_groups'] += sum(len(g) > 1 for g in actual)
    return actual


def switch_route(route, barrier):
    global AUDITING
    if crossover.control._probe_game is None:
        crossover.control._probe_game = crossover.game.Game(seed=1203)
    crossover.game.Game.clone = memory_clone
    observation_encoder.install()
    AUDITING = route == 'audit'
    choices._externally_referenced = {'reference': rune_scan.reference, 'optimized': rune_scan.scan,
                                      'audit': audited_scan}[route]
    search.action_groups = audited_groups if AUDITING else GROUPS
    barrier.wait(timeout=120)
    return os.getpid()


def measured_job(job):
    COUNTS.clear()
    result = crossover.control.observed_job(job)
    if AUDITING:
        if not COUNTS['menus'] or COUNTS['groups'] != COUNTS['representatives']:
            raise RuntimeError('Missing action-group coverage')
        # The existing crossover transports per-game audit counters in this file.
        atomic_json(Path(job['folder'])/'observations.json', COUNTS)
    return result


def main():
    package = Path(rune_scan.__file__).parent
    names = ['benchmark_rune_scan.py','rune_scan/scan.cpp','rune_scan/__init__.py',
             'rune_scan/' + Path(rune_scan._rune_scan.__file__).name]
    hashes = {name:file_sha(ROOT/'scripts'/name) for name in names}
    marker = crossover.RUN/'observation-ready.json'
    marker_hash = file_sha(marker)
    def publish(path, report):
        saved = copy.deepcopy(report)
        saved['sources'].update(hashes)
        saved['observation_ready_sha256'] = marker_hash
        for row in saved['trials']:
            for diagnostic in row['diagnostics']:
                if 'observations' in diagnostic:
                    diagnostic['rune_audit'] = diagnostic.pop('observations')
        atomic_json(path, saved)
    with patch.multiple(crossover, OUT=OUT, switch_encoder=switch_route,
                        measured_job=measured_job, atomic_json=publish):
        crossover.main()


if __name__ == '__main__':
    multiprocessing.freeze_support()
    main()
