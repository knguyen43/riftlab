"""Gate and launch the verified self-play encoder on the existing clone runtime."""
from pathlib import Path
import json
import math
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.clone_pool import initialize_clone
from scripts.elo_ladder import file_sha, ladder_lock
from scripts.farm_io import atomic_json
from scripts.train_headless import run_lock
from scripts.train_clone import selected_pool as clone_pool

SOURCES=('observation_encoder.py','benchmark_observation.py','train_observation.py')


def eligible(report):
    if (report.get('passed') is not True or report['workers']!=16 or report['games_per_batch']!=32
            or report['max_calibration_ratio']!=1.15 or len(report['trials'])!=6):
        return False
    seeds=set()
    for block in (0,1):
        pair={row['route']:row for row in report['trials'] if row['block']==block}
        if set(pair)!={'reference','optimized','audit'}:
            return False
        ref,opt,audit=pair['reference'],pair['optimized'],pair['audit']
        if not 0 < opt['seconds'] < ref['seconds']:
            return False
        for metric in ('probe_wall','probe_cpu'):
            lo,hi=sorted((ref[metric],opt[metric]))
            if not (math.isfinite(hi) and lo>0 and hi<=1.15*lo):
                return False
        checks=ref['checks']
        if (len(checks)!=32 or seeds.intersection(checks) or checks!=opt['checks'] or checks!=audit['checks']
                or any(not c['arrays'] or not c['game_sha256'] for c in checks.values())):
            return False
        seeds.update(checks)
        if len(audit['diagnostics'])!=32:
            return False
        for row in audit['diagnostics']:
            counts=row['observations']
            if min(counts[k] for k in ('canonical','raw','chance_keys'))<=0:
                return False
            if counts['raw']!=counts['canonical']+counts['chance_keys']:
                return False
    return True


def verified_archive(source,destination):
    from scripts.search_budget import copy_verified
    if not destination.exists():
        copy_verified(source,destination)
    if file_sha(source)!=file_sha(destination):
        raise ValueError('Archived encoder evidence differs')


def deploy(run,report_path):
    from scripts.efficient_runtime import verify_profile
    from riftlab_stable.champion import read_champion,checkpoint
    run,report_path=Path(run).resolve(),Path(report_path)
    with run_lock(run.parent/('.'+run.name+'-launcher')),run_lock(run),ladder_lock(run):
        report=json.loads(report_path.read_text())
        summary=json.loads((run/'summary.json').read_text())
        verify_profile(json.loads((run/'config.json').read_text()))
        if (not eligible(report) or report['config_sha256']!=file_sha(run/'config.json') or
                summary['status']!='complete' or summary['latest_iteration']!=report['boundary'] or
                file_sha(checkpoint(run,read_champion(run)))!=report['actor_sha256']):
            raise ValueError('Observation benchmark gate or run identity differs')
        for name in ('clone_pool.py','benchmark_clone_controlled.py','benchmark_observation.py','observation_encoder.py'):
            if report['sources'][name]!=file_sha(ROOT/'scripts'/name):
                raise ValueError('Benchmarked source changed')
        archive=run/'runtime-upgrade'/f"observation-{report['boundary']}"
        archive.mkdir(parents=True,exist_ok=True)
        verified_archive(report_path,archive/'benchmark.json')
        for name in SOURCES:
            verified_archive(ROOT/'scripts'/name,archive/name)
        marker=dict(boundary=report['boundary'],sources={n:file_sha(archive/n) for n in SOURCES},
                    config_sha256=report['config_sha256'],benchmark_sha256=file_sha(archive/'benchmark.json'),
                    clone_ready_sha256=file_sha(run/'clone-ready.json'))
        atomic_json(run/'observation-ready.json',marker)


def initialize_actor(*args):
    from scripts.observation_encoder import install
    initialize_clone(*args)
    install()


def selected_pool(profile,actor,workers,threads,execution,base,settings,run,*,noise_fraction):
    marker=json.loads((run/'observation-ready.json').read_text())
    archive=run/'runtime-upgrade'/f"observation-{marker['boundary']}"/'benchmark.json'
    if (any(marker['sources'][n]!=file_sha(ROOT/'scripts'/n) for n in SOURCES) or
            marker['benchmark_sha256']!=file_sha(archive) or marker['config_sha256']!=file_sha(run/'config.json') or
            marker['clone_ready_sha256']!=file_sha(run/'clone-ready.json')):
        raise ValueError('Observation runtime differs from deployment evidence')
    print('Self-play encoder: benchmark-verified sparse canonical encoding.',flush=True)
    with patch('scripts.clone_pool.initialize_clone',initialize_actor):
        return clone_pool(profile,actor,workers,threads,execution,base,settings,run,noise_fraction=noise_fraction)


if __name__=='__main__':
    from scripts.train_efficient import main
    with patch('scripts.efficient_runtime.make_pool',selected_pool):
        raise SystemExit(main())
