"""Gate the actor-local native rune-reference scanner on the full matched crossover."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from scripts.elo_ladder import file_sha,ladder_lock
from scripts.farm_io import atomic_json
from scripts.train_headless import run_lock
from scripts.train_observation import initialize_actor as initialize_observation
from scripts.train_observation import selected_pool as observation_pool, verified_archive


def eligible(report):
    if (report.get('passed') is not True or report['workers']!=16 or report['games_per_batch']!=32
            or report['max_calibration_ratio']!=1.15 or len(report['trials'])!=6):
        return False
    used=set()
    for block in (0,1):
        pair={t['route']:t for t in report['trials'] if t['block']==block}
        if set(pair)!={'reference','optimized','audit'}: return False
        ref,opt,audit=pair['reference'],pair['optimized'],pair['audit']
        if not 0<opt['seconds']<ref['seconds']: return False
        for k in ('probe_wall','probe_cpu'):
            lo,hi=sorted((ref[k],opt[k]))
            if not (lo>0 and hi/lo<=1.15): return False
        checks=ref['checks']
        if (len(checks)!=32 or used.intersection(checks) or checks!=opt['checks'] or checks!=audit['checks']
                or any(not g['arrays'] or not g['game_sha256'] for g in checks.values())):
            return False
        used.update(checks)
        if len(audit['diagnostics'])!=32: return False
        counts=[d['rune_audit'] for d in audit['diagnostics']]
        if any(c['menus']<=0 or c['groups']<=0 or c['groups']!=c['representatives'] for c in counts):
            return False
        if not all(sum(c.get(k,0) for c in counts)>0 for k in ('reference_scans','merged_groups')):
            return False
    return True


def sources():
    from scripts.rune_scan import _rune_scan
    return ('train_rune_scan.py','benchmark_rune_scan.py','rune_scan/scan.cpp',
            'rune_scan/build.py','rune_scan/__init__.py','rune_scan/'+Path(_rune_scan.__file__).name)


def deploy(run, report_path):
    from riftlab_stable.champion import checkpoint,read_champion
    from scripts.efficient_runtime import verify_profile
    run=Path(run).resolve()
    with run_lock(run.parent/('.'+run.name+'-launcher')),run_lock(run),ladder_lock(run):
        report=json.loads(report_path.read_text())
        summary=json.loads((run/'summary.json').read_text())
        verify_profile(json.loads((run/'config.json').read_text()))
        if (not eligible(report) or summary['status']!='complete' or summary['latest_iteration']!=report['boundary']
                or file_sha(run/'config.json')!=report['config_sha256']
                or file_sha(run/'observation-ready.json')!=report['observation_ready_sha256']
                or file_sha(checkpoint(run,read_champion(run)))!=report['actor_sha256']):
            raise ValueError('Rune benchmark or run identity differs')
        for name,digest in report['sources'].items():
            if file_sha(ROOT/'scripts'/name)!=digest: raise ValueError('Benchmarked code changed')
        archive=run/'runtime-upgrade'/f"rune-scan-{report['boundary']}"
        archive.mkdir(parents=True,exist_ok=True)
        verified_archive(report_path,archive/'benchmark.json')
        for name in sources():
            verified_archive(ROOT/'scripts'/name,archive/name)
        atomic_json(run/'rune-scan-ready.json',dict(boundary=report['boundary'],
                    config_sha256=report['config_sha256'],observation_ready_sha256=report['observation_ready_sha256'],
                    benchmark_sha256=file_sha(report_path),sources={n:file_sha(archive/n) for n in sources()}))


def initialize_actor(*args):
    from scripts.rune_scan import install
    initialize_observation(*args)
    install()


def selected_pool(profile,actor,workers,threads,execution,base,settings,run,*,noise_fraction):
    marker=json.loads((run/'rune-scan-ready.json').read_text())
    archive=run/'runtime-upgrade'/f"rune-scan-{marker['boundary']}"/'benchmark.json'
    if (any(file_sha(ROOT/'scripts'/n)!=marker['sources'][n] for n in sources())
            or file_sha(archive)!=marker['benchmark_sha256']
            or file_sha(run/'config.json')!=marker['config_sha256']
            or file_sha(run/'observation-ready.json')!=marker['observation_ready_sha256']):
        raise ValueError('Rune scanner runtime differs from benchmark evidence')
    print('Self-play rune scanner: verified native traversal.',flush=True)
    with patch('scripts.train_observation.initialize_actor',initialize_actor):
        return observation_pool(profile,actor,workers,threads,execution,base,settings,run,noise_fraction=noise_fraction)


if __name__=='__main__':
    from scripts.train_efficient import main
    with patch('scripts.efficient_runtime.make_pool',selected_pool):
        raise SystemExit(main())
