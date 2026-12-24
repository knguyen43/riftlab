"""Counterbalanced 16-worker, 32-game clone benchmark with exact array/trace gates."""
from contextlib import ExitStack
from dataclasses import replace
import hashlib
import json
import multiprocessing as mp
from pathlib import Path
import sys
import tempfile
import time
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.elo_ladder import file_sha, ladder_lock
from scripts.train_headless import run_lock
from scripts.farm_io import atomic_json
from scripts.local_cpu_pool import CpuNoisePool
from scripts.clone_pool import ClonePool
from scripts.benchmark_runtime import warm_worker
from scripts.efficient_runtime import verify_profile
from scripts.checkpoint_io import load_checkpoint
from riftlab_noise.runtime import activated
from riftlab_stable.runtime import Settings as Base
from riftlab_adaptive.runtime import Settings
from riftlab_stable.champion import read_champion, checkpoint
from riftbound_zero.train import TrainingConfig
from riftlab_canonical import game
import torch

RUN = ROOT/'runs/irelia-learner-020'
OUT = ROOT/'research/clone-benchmark-2026-12-16'
ORDER = [(0,'reference'),(0,'clone'),(1,'clone'),(1,'reference')]


def signature(record, shard):
    with ZipFile(shard) as archive:
        names = sorted(archive.namelist())
        if not names or len(set(names)) != len(names):
            raise ValueError('Invalid training archive')
        arrays = {key:hashlib.sha256(archive.read(key)).hexdigest() for key in names}
    fields = ('seed','trace','decisions','outcome','termination_reason','fastplay','status','actor','selfplay_root_noise_fraction')
    game_record = {k:record[k] for k in fields}
    return {'game_sha256': hashlib.sha256(json.dumps(game_record,sort_keys=True).encode()).hexdigest(),
            'arrays': arrays, 'decisions':record['decisions'], 'simulations':record['fastplay']['performed_simulations']}


def main():
    run = RUN.resolve()
    OUT.mkdir(exist_ok=True)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    with ExitStack() as stack:
        for lock in (run_lock(run.parent/('.'+run.name+'-launcher')),run_lock(run),ladder_lock(run)):
            stack.enter_context(lock)
        config = json.loads((run/'config.json').read_text())
        profile = verify_profile(config)
        summary = json.loads((run/'summary.json').read_text())
        if summary['status']!='complete' or profile['selfplay_inference']!='local_cpu':
            raise ValueError('Expected idle committed CPU run')
        cfg = TrainingConfig(**config['training'],iterations=1,time_limit=sys.float_info.max)
        if cfg.games!=32: raise ValueError('Expected the production 32-game batch')
        p=config['provenance']
        execution=p['acceleration']['execution']
        base,settings=Base(**p['stability']['settings']),Settings(**p['adaptive']['settings'])
        noise=p['selfplay_noise']['fraction']
        actor=read_champion(run)
        model,_=load_checkpoint(checkpoint(run,actor),provenance=p)
        boundary=summary['latest_iteration']
        result={'boundary':boundary,'config_sha256':file_sha(run/'config.json'),'champion':actor['iteration'],
                'actor_sha256':file_sha(checkpoint(run,actor)),'workers':16,'games_per_batch':cfg.games,
                'sources':{name:file_sha(ROOT/'scripts'/name) for name in ('clone_pool.py','benchmark_clone.py')},'trials':[]}
        stack.enter_context(activated(execution,base,settings,noise_fraction=noise))
        manager=stack.enter_context(mp.get_context('spawn').Manager())
        for block,route in ORDER:
            pool_type=ClonePool if route=='clone' else CpuNoisePool
            with tempfile.TemporaryDirectory(prefix='clone-trial-',dir=run.parent) as tmp, pool_type(
                    16,cfg.torch_threads,execution,base,settings,run,noise_fraction=noise) as pool:
                def jobs(folder,recipe,iteration):
                    return pool.jobs(Path(tmp)/folder,model,recipe,game.__name__,p['game_config'],p,iteration,None)
                barrier=manager.Barrier(16)
                warm=jobs('warm',replace(cfg,games=16,max_decisions=8),3_000_000+block)
                futures=[pool.executor.submit(warm_worker,j,barrier) for j in warm]
                if len({f.result() for f in futures})!=16: raise RuntimeError('Worker warmup incomplete')
                print('Measuring',block,route,flush=True)
                t=time.perf_counter()
                work=jobs('measured',cfg,2_000_000+boundary+block)
                records=list(pool.collect(work))
                elapsed=time.perf_counter()-t
                if len(records)!=cfg.games or pool.stats['cached_games'] or any(r['status']!='completed' for r in records):
                    raise RuntimeError('Incomplete or cached batch')
                checks={}
                for job,r in zip(work,records):
                    if job['seed']!=r['seed'] or len(r['samples'])!=r['decisions']:
                        raise ValueError('Game identity or sample count differs')
                    checks[str(r['seed'])]=signature(r,Path(job['folder'])/'samples.npz')
                if len(checks)!=32: raise RuntimeError('Repeated seed')
                del records
                row={'block':block,'route':route,'seconds':elapsed,'checks':checks,'pool':pool.stats}
                result['trials'].append(row)
                atomic_json(OUT/'progress.json',result)
                print('Finished',block,route,elapsed,flush=True)
        passed=True
        for block in (0,1):
            runs={r['route']:r for r in result['trials'] if r['block']==block}
            passed &= runs['reference']['checks']==runs['clone']['checks'] and runs['clone']['seconds']<runs['reference']['seconds']
        result['passed']=passed
        atomic_json(OUT/'result.json',result)
        print('Deployment gate:',passed,flush=True)

if __name__=='__main__':
    mp.freeze_support()
    main()
