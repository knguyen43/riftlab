"""Enable the verified cloning implementation only in this run's self-play workers."""
from pathlib import Path
import json
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.elo_ladder import file_sha,ladder_lock
from scripts.train_headless import run_lock
from scripts.farm_io import atomic_json


def eligible(report):
    trials=report['trials']
    if len(trials)!=4 or report['workers']!=16 or report['games_per_batch']!=32 or not report['passed']:
        return False
    distinct=set()
    for block in (0,1):
        pair={row['route']:row for row in trials if row['block']==block}
        if set(pair)!={'reference','clone'}: return False
        ref,clone=pair['reference'],pair['clone']
        if not 0 < clone['seconds'] < ref['seconds']: return False
        if 'benchmark_clone_controlled.py' in report.get('sources',{}):
            if report.get('max_calibration_ratio')!=1.15: return False
            for key in ('probe_cpu','probe_wall'):
                values=ref[key],clone[key]
                if min(values)<=0 or max(values)>1.15*min(values): return False
        if len(ref['checks'])!=32 or ref['checks']!=clone['checks'] or distinct.intersection(ref['checks']): return False
        if any(not x['arrays'] for x in ref['checks'].values()): return False
        distinct.update(ref['checks'])
    return True


def deploy(run, report_path):
    from scripts.efficient_runtime import verify_profile
    from riftlab_stable.champion import read_champion,checkpoint
    from scripts.search_budget import copy_verified
    run=Path(run).resolve()
    with run_lock(run.parent/('.'+run.name+'-launcher')),run_lock(run),ladder_lock(run):
        report=json.loads(Path(report_path).read_text())
        cfg=json.loads((run/'config.json').read_text())
        verify_profile(cfg)
        summary=json.loads((run/'summary.json').read_text())
        if (not eligible(report) or report['config_sha256']!=file_sha(run/'config.json') or
                summary['status']!='complete' or summary['latest_iteration']!=report['boundary'] or
                report['actor_sha256']!=file_sha(checkpoint(run,read_champion(run)))):
            raise ValueError('Clone deployment evidence differs from run')
        names=['clone_pool.py','benchmark_clone.py']
        if 'benchmark_clone_controlled.py' in report['sources']:
            names.append('benchmark_clone_controlled.py')
        sources={name:file_sha(ROOT/'scripts'/name) for name in ['train_clone.py',*names]}
        if any(report['sources'][name]!=sources[name] for name in names):
            raise ValueError('Benchmarked implementation has changed')
        archive=run/'runtime-upgrade'/f"clone-{report['boundary']}"
        archive.mkdir(parents=True,exist_ok=True)
        for name in sources:
            destination=archive/name
            if not destination.exists():
                copy_verified(ROOT/'scripts'/name,destination)
            if file_sha(destination)!=sources[name]:
                raise ValueError('Archived clone source differs')
        if not (archive/'benchmark.json').exists():
            copy_verified(Path(report_path),archive/'benchmark.json')
        if file_sha(archive/'benchmark.json')!=file_sha(report_path):
            raise ValueError('Archived benchmark differs')
        marker={'sources':sources,'boundary':report['boundary'],'config_sha256':report['config_sha256'],
                'benchmark_sha256':file_sha(archive/'benchmark.json')}
        atomic_json(run/'clone-ready.json',marker)


def selected_pool(profile,actor,workers,threads,execution,base,settings,run,*,noise_fraction):
    from scripts.clone_pool import ClonePool
    marker=json.loads((run/'clone-ready.json').read_text())
    for name in ('train_clone.py','clone_pool.py','benchmark_clone.py'):
        if marker['sources'][name]!=file_sha(ROOT/'scripts'/name):
            raise ValueError('Clone runtime source changed')
    archived=run/'runtime-upgrade'/f"clone-{marker['boundary']}"/'benchmark.json'
    if (profile['selfplay_inference']!='local_cpu' or marker['config_sha256']!=file_sha(run/'config.json') or
            marker['benchmark_sha256']!=file_sha(archived)):
        raise ValueError('Clone runtime configuration or evidence changed')
    print('Self-play clone: verified in-memory protocol 5.',flush=True)
    return ClonePool(workers,threads,execution,base,settings,run,noise_fraction=noise_fraction,actor=actor)


if __name__=='__main__':
    from scripts.train_efficient import main
    with patch('scripts.efficient_runtime.make_pool',selected_pool):
        raise SystemExit(main())
