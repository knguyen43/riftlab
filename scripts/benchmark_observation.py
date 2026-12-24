"""Use the controlled clone crossover design for an observation-only change."""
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
from riftbound_zero.train import TrainingConfig
from riftlab_adaptive.runtime import Settings
from riftlab_noise.runtime import activated
from riftlab_stable.runtime import Settings as Base
from riftlab_stable.champion import read_champion,checkpoint
from scripts.benchmark_clone import signature,RUN
from scripts.benchmark_runtime import warm_worker
from scripts.checkpoint_io import load_checkpoint
from scripts.clone_pool import memory_clone
from scripts.efficient_runtime import verify_profile
from scripts.elo_ladder import file_sha,ladder_lock
from scripts.farm_io import atomic_json
from scripts.local_cpu_pool import CpuNoisePool
from scripts.train_headless import run_lock


import numpy as np
from riftlab_canonical import encoding
from scripts import observation_encoder as candidate
from scripts import benchmark_clone_controlled as control

REFERENCE_ENCODE=encoding.encode
REFERENCE_RAW=encoding.legacy_encode
REFERENCE_KEY=game.Game.observation_key
CANDIDATE_RAW=candidate.raw_features
_counts={}
_route=None


def identical(left,right):
    if left.shape!=right.shape or left.dtype!=right.dtype or left.tobytes()!=right.tobytes():
        raise ValueError('Observation bytes differ')


def audited_raw(board,viewer):
    result=CANDIDATE_RAW(board,viewer)
    identical(result,REFERENCE_RAW(board,viewer))
    _counts['raw']+=1
    return result


def audited_encode(board,viewer):
    result=candidate.encode(board,viewer)
    identical(result,REFERENCE_ENCODE(board,viewer))
    _counts['canonical']+=1
    return result


def audited_key(board,viewer):
    # Evaluate the actual key method on both encoders, with the same search state and seat.
    result=REFERENCE_KEY(board,viewer)
    game.legacy_encode=REFERENCE_RAW
    try:
        expected=REFERENCE_KEY(board,viewer)
    finally:
        game.legacy_encode=audited_raw
    if result!=expected:
        raise ValueError('Search chance key differs')
    _counts['chance_keys']+=1
    return result


def switch_encoder(route,barrier):
    global _route
    if control._probe_game is None:
        control._probe_game=game.Game(seed=1203)
    _route=route
    game.Game.clone=memory_clone
    game.Game.observation_key=REFERENCE_KEY
    candidate.raw_features=CANDIDATE_RAW
    if route=='reference':
        game.encode=encoding.encode=REFERENCE_ENCODE
        game.legacy_encode=REFERENCE_RAW
    elif route=='optimized':
        candidate.install()
    elif route=='audit':
        candidate.raw_features=game.legacy_encode=audited_raw
        game.encode=encoding.encode=audited_encode
        game.Game.observation_key=audited_key
    else:
        raise ValueError('Unknown observation mode')
    barrier.wait(timeout=120)
    return os.getpid()


def measured_job(job):
    _counts.update(raw=0,canonical=0,chance_keys=0)
    result=control.observed_job(job)
    if _route=='audit':
        if min(_counts.values())<=0:
            raise ValueError('Missing differential observation coverage')
        atomic_json(Path(job['folder'])/'observations.json',_counts)
    return result

OUT=ROOT/'research/observation-benchmark-controlled-2026-12-16'
TOLERANCE=control.TOLERANCE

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
        if not (run/'clone-ready.json').exists(): raise ValueError('Clone runtime is required')
        report={'boundary':boundary,'workers':16,'games_per_batch':32,'champion':actor['iteration'],
                'config_sha256':file_sha(cfg_file),'actor_sha256':file_sha(checkpoint(run,actor)),
                'sources':{n:file_sha(ROOT/'scripts'/n) for n in ('clone_pool.py','benchmark_clone_controlled.py','benchmark_observation.py','observation_encoder.py')},
                'max_calibration_ratio':TOLERANCE,'trials':[]}
        stack.enter_context(activated(execution,base,settings,noise_fraction=noise))
        manager=stack.enter_context(mp.get_context('spawn').Manager())
        pool=stack.enter_context(CpuNoisePool(16,cfg.torch_threads,execution,base,settings,run,noise_fraction=noise))
        tmp=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=run.parent,prefix='controlled-observation-')))
        def jobs(name,recipe,iteration):
            return pool.jobs(tmp/name,model,recipe,game.__name__,p['game_config'],p,iteration,None)
        def synchronize(route):
            barrier=manager.Barrier(16)
            futures=[pool.executor.submit(switch_encoder,route,barrier) for _ in range(16)]
            return sorted(f.result() for f in futures)
        pids=synchronize('reference')
        if len(set(pids))!=16: raise RuntimeError('Worker count differs')
        # Sustained common warmup; retain weights, OS processes and initialized engine for all four trials.
        barrier=manager.Barrier(16)
        warm=jobs('warm',replace(cfg,games=16,max_decisions=96),4_000_000)
        print('Warming all workers',flush=True)
        futures=[pool.executor.submit(warm_worker,j,barrier) for j in warm]
        if sorted(f.result() for f in futures)!=pids: raise RuntimeError('Warmup worker mismatch')
        for block,route in [(0,'reference'),(0,'optimized'),(1,'optimized'),(1,'reference'),(0,'audit'),(1,'audit')]:
            if synchronize(route)!=pids: raise RuntimeError('Worker population changed')
            print('Measuring',block,route,flush=True)
            tick=time.perf_counter()
            work=jobs(f'{block}-{route}',cfg,2_000_000+boundary+block)
            with patch.object(farm,'_play',measured_job):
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
                diagnostic=json.loads((folder/'control.json').read_text())
                if route=='audit': diagnostic['observations']=json.loads((folder/'observations.json').read_text())
                diagnostics.append(diagnostic)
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
            a,b=pair['reference'],pair['optimized']
            calibrated=all(control.matched(a[k],b[k]) for k in ('probe_wall','probe_cpu'))
            exact=len(a['checks'])==32 and a['checks']==b['checks']==pair['audit']['checks']
            win=b['seconds']<a['seconds']
            comparisons.append(dict(block=block,calibration_matched=calibrated,exact=exact,optimized_faster=win))
            passed &= calibrated and exact and win
        report.update(comparisons=comparisons,passed=passed)
        atomic_json(OUT/'result.json',report)
        print(comparisons,flush=True)

if __name__=='__main__':
    mp.freeze_support()
    main()
