"""Same-process, warmed crossover with route-independent calibration in each live worker."""
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from statistics import median
import json
import multiprocessing as mp
import os
import sys
import tempfile
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import torch
import riftlab_farm.pool as farm
from riftlab_canonical import game
from riftbound_zero.game import Game as Engine
from riftbound_zero.train import TrainingConfig
from riftlab_adaptive.runtime import Settings
from riftlab_noise.runtime import activated
from riftlab_stable.runtime import Settings as Base
from riftlab_stable.champion import read_champion,checkpoint
from scripts.benchmark_clone import signature,ORDER,RUN
from scripts.benchmark_runtime import warm_worker
from scripts.checkpoint_io import load_checkpoint
from scripts.clone_pool import memory_clone
from scripts.efficient_runtime import verify_profile
from scripts.elo_ladder import file_sha,ladder_lock
from scripts.farm_io import atomic_json
from scripts.local_cpu_pool import CpuNoisePool
from scripts.train_headless import run_lock

OUT=ROOT/'research/clone-benchmark-controlled-2026-12-16'
TOLERANCE=1.15
_probe_game=None


def switch(route,barrier):
    global _probe_game
    if _probe_game is None:
        _probe_game=game.Game(seed=1203)
    game.Game.clone=memory_clone if route=='clone' else Engine.clone
    barrier.wait(timeout=120)
    return os.getpid()


def calibration():
    # Always use the original clone on an identical, private, untouched board.
    wall,cpu=time.perf_counter(),time.process_time()
    for _ in range(96):
        Engine.clone(_probe_game)
    return [time.perf_counter()-wall,time.process_time()-cpu]


def observed_job(job):
    before=calibration()
    cpu=time.process_time()
    result=farm._play(job)
    cpu=time.process_time()-cpu
    after=calibration()
    atomic_json(Path(job['folder'])/'control.json',dict(before=before,after=after,game_cpu=cpu,pid=os.getpid()))
    return result


def matched(a,b):
    return min(a,b)>0 and max(a,b)/min(a,b)<=TOLERANCE


def main():
    run=RUN.resolve()
    OUT.mkdir(exist_ok=False)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    with ExitStack() as stack:
        for lock in (run_lock(run.parent/('.'+run.name+'-launcher')),run_lock(run),ladder_lock(run)):
            stack.enter_context(lock)
        cfg_file=run/'config.json'
        config=json.loads(cfg_file.read_text())
        profile=verify_profile(config)
        summary=json.loads((run/'summary.json').read_text())
        cfg=TrainingConfig(**config['training'],iterations=1,time_limit=sys.float_info.max)
        if summary['status']!='complete' or profile['selfplay_inference']!='local_cpu' or cfg.games!=32:
            raise ValueError('Unexpected production state')
        p=config['provenance']
        execution=p['acceleration']['execution']
        base,settings=Base(**p['stability']['settings']),Settings(**p['adaptive']['settings'])
        noise=p['selfplay_noise']['fraction']
        actor=read_champion(run)
        model,_=load_checkpoint(checkpoint(run,actor),provenance=p)
        boundary=summary['latest_iteration']
        report={'boundary':boundary,'workers':16,'games_per_batch':32,'champion':actor['iteration'],
                'config_sha256':file_sha(cfg_file),'actor_sha256':file_sha(checkpoint(run,actor)),
                'sources':{n:file_sha(ROOT/'scripts'/n) for n in ('clone_pool.py','benchmark_clone.py','benchmark_clone_controlled.py')},
                'max_calibration_ratio':TOLERANCE,'trials':[]}
        stack.enter_context(activated(execution,base,settings,noise_fraction=noise))
        manager=stack.enter_context(mp.get_context('spawn').Manager())
        pool=stack.enter_context(CpuNoisePool(16,cfg.torch_threads,execution,base,settings,run,noise_fraction=noise))
        tmp=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=run.parent,prefix='controlled-clone-')))
        def jobs(name,recipe,iteration):
            return pool.jobs(tmp/name,model,recipe,game.__name__,p['game_config'],p,iteration,None)
        def synchronize(route):
            barrier=manager.Barrier(16)
            futures=[pool.executor.submit(switch,route,barrier) for _ in range(16)]
            return sorted(f.result() for f in futures)
        pids=synchronize('reference')
        if len(set(pids))!=16: raise RuntimeError('Worker count differs')
        # Sustained common warmup; retain weights, OS processes and initialized engine for all four trials.
        barrier=manager.Barrier(16)
        warm=jobs('warm',replace(cfg,games=16,max_decisions=96),4_000_000)
        print('Warming all workers',flush=True)
        futures=[pool.executor.submit(warm_worker,j,barrier) for j in warm]
        if sorted(f.result() for f in futures)!=pids: raise RuntimeError('Warmup worker mismatch')
        for block,route in ORDER:
            if synchronize(route)!=pids: raise RuntimeError('Worker population changed')
            print('Measuring',block,route,flush=True)
            tick=time.perf_counter()
            work=jobs(f'{block}-{route}',cfg,2_000_000+boundary+block)
            with patch.object(farm,'_play',observed_job):
                records=list(pool.collect(work))
            seconds=time.perf_counter()-tick
            if len(records)!=32 or pool.stats['cached_games']: raise ValueError('Invalid batch')
            checks={}
            diagnostics=[]
            for job,r in zip(work,records):
                if job['seed']!=r['seed'] or r['status']!='completed' or len(r['samples'])!=r['decisions']:
                    raise ValueError('Incomplete game or missing samples')
                folder=Path(job['folder'])
                checks[str(r['seed'])]=signature(r,folder/'samples.npz')
                diagnostics.append(json.loads((folder/'control.json').read_text()))
            del records
            samples=[d[key] for d in diagnostics for key in ('before','after')]
            row=dict(block=block,route=route,seconds=seconds,checks=checks,pool=dict(pool.stats),
                     probe_wall=median(s[0] for s in samples),probe_cpu=median(s[1] for s in samples),
                     actor_cpu=sum(d['game_cpu'] for d in diagnostics),diagnostics=diagnostics)
            report['trials'].append(row)
            atomic_json(OUT/'progress.json',report)
            print('Finished',block,route,seconds,row['probe_wall'],row['probe_cpu'],flush=True)
        passed=True
        comparisons=[]
        for block in (0,1):
            pair={t['route']:t for t in report['trials'] if t['block']==block}
            a,b=pair['reference'],pair['clone']
            control=all(matched(a[k],b[k]) for k in ('probe_wall','probe_cpu'))
            exact=a['checks']==b['checks']
            win=b['seconds']<a['seconds']
            comparisons.append(dict(block=block,calibration_matched=control,exact=exact,clone_faster=win))
            passed &= control and exact and win
        report.update(comparisons=comparisons,passed=passed)
        atomic_json(OUT/'result.json',report)
        print(comparisons,flush=True)

if __name__=='__main__':
    mp.freeze_support()
    main()
