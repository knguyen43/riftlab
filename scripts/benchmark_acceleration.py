"""Measure real accelerator parity, network throughput and optional self-play."""
import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

import numpy as np
import torch

from riftbound_zero import game
from riftbound_zero.network import Evaluator, load_checkpoint
from riftbound_zero.train import TrainingConfig, provenance_for, optimize as reference_optimize, episode
from riftlab_accel import runtime
from riftlab_accel.inference import BatchNetwork
from riftlab_accel.pool import BatchedPool
from riftlab_accel.training import optimize
from riftlab_farm.pool import SelfPlayPool, model_hash
from scripts.farm_io import atomic_json


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint',type=Path,default=ROOT/'runs/irelia-farm-006/models/best.pt')
    parser.add_argument('--backend',choices=['cpu','cuda','directml'],default='directml')
    parser.add_argument('--games',type=int,default=0)
    parser.add_argument('--workers',type=int,default=8)
    parser.add_argument('--simulations',type=int,default=16)
    parser.add_argument('--wait-ms',type=float,default=.25)
    parser.add_argument('--output',type=Path,default=ROOT/'research/gpu-benchmark.json')
    args=parser.parse_args()
    torch.set_num_threads(1)
    model,payload=load_checkpoint(args.checkpoint)
    config=payload['provenance']['game_config']
    runtime.assert_semantics(payload['provenance'],game,config)
    settings=runtime.execution_settings(args.backend,wait_ms=args.wait_ms)
    cpu,accelerated=BatchNetwork(model),BatchNetwork(model,args.backend)
    rng=np.random.default_rng(532117)
    report={'status':'running','device':settings,'source_checkpoint':str(args.checkpoint.resolve()),
            'source_runtime':payload['provenance']['runtime'],'benchmark_runtime':provenance_for(game,config)['runtime'],
            'model_sha256':model_hash(model),'network':[]}
    requests=[]
    for seed in range(128):
        g=game.Game(seed+53000,config)
        # Include real observations past setup, not only random dense features.
        for _ in range(seed%40):
            if g.over: break
            legal=g.legal();g.step(legal[int(rng.integers(len(legal)))])
        requests.append((g.encode(g.to_move),g.legal(),2))
    for count in (1,4,8,16,32,64,128):
        chunk=requests[:count]
        expected=cpu(chunk);actual=accelerated(chunk)
        max_error=max(float(np.max(np.abs(a-b))) if len(a) else 0 for left,right in zip(expected,actual) for a,b in zip(left,right))
        for left,right in zip(expected,actual):
            for a,b in zip(left,right):np.testing.assert_allclose(a,b,atol=2e-5,rtol=1e-4)
        times=[]
        for evaluator in (cpu,accelerated):
            for _ in range(3):evaluator(chunk)
            start=time.perf_counter()
            for _ in range(20):evaluator(chunk)
            times.append((time.perf_counter()-start)/20)
        row={'batch':count,'cpu_seconds':times[0],'gpu_seconds':times[1],'speedup':times[0]/times[1],
             'max_absolute_error':max_error}
        report['network'].append(row);print(json.dumps(row),flush=True)
        atomic_json(args.output,report)
    training_game=episode(game.Game,Evaluator(model),seed=53_280,simulations=4,max_decisions=1600,
                          temperature_decisions=1600,game_config=config)
    if training_game['status']!='completed':raise RuntimeError('Training parity fixture did not complete')
    rows=training_game['samples'][:64]
    before=[copy.deepcopy(model),copy.deepcopy(model)]
    opts=[torch.optim.AdamW(m.parameters(),lr=.001,weight_decay=1e-4) for m in before]
    start=time.perf_counter()
    ref=reference_optimize(before[0],opts[0],rows,steps=8,batch_size=64,rng=np.random.default_rng(53))
    cpu_seconds=time.perf_counter()-start
    with runtime.activated(settings):
        got=optimize(before[1],opts[1],rows,steps=8,batch_size=64,rng=np.random.default_rng(53))
    max_parameter_error=max(float((v-before[1].state_dict()[k]).abs().max()) for k,v in before[0].state_dict().items())
    # Accumulated float32 gradients/updates can diverge slightly across devices.
    report['training']={'steps':8,'cpu_seconds':cpu_seconds,'accelerated':got,'reference':ref,'max_parameter_error':max_parameter_error}
    print(json.dumps(report['training']),flush=True);atomic_json(args.output,report)
    for k,v in before[0].state_dict().items():torch.testing.assert_close(v,before[1].state_dict()[k],atol=2e-4,rtol=2e-3)
    if not all(int(s['step'])==8 for s in opts[1].state.values()):raise RuntimeError('GPU optimizer did not update all trained parameters')
    if args.games:
        cfg=TrainingConfig(games=args.games,simulations=args.simulations,max_decisions=1600,hidden=model.config['hidden'],
            blocks=model.config['blocks'],temperature_decisions=1600,seed=931_775)
        results=[]
        with tempfile.TemporaryDirectory(prefix='riftlab-gpu-benchmark-') as temp:
            from riftlab_farm.provenance import provenance_for as farm_provenance
            with SelfPlayPool(args.workers) as pool:
                jobs=pool.jobs(Path(temp)/'cpu',model,cfg,game.__name__,config,farm_provenance(game,config),1,None)
                started=time.perf_counter();records=list(pool.collect(jobs));elapsed=time.perf_counter()-started
                results.append({'route':'independent CPU workers','seconds':elapsed,'stats':pool.stats,
                                'completed':sum(r['status']=='completed' for r in records),
                                'decisions':sum(r['decisions'] for r in records),
                                'inference_calls':sum(r['farm']['inference_calls'] for r in records)})
            with runtime.activated(settings),BatchedPool(args.workers,1,settings) as pool:
                jobs=pool.jobs(Path(temp)/'gpu',model,cfg,game.__name__,config,runtime.provenance_for(game,config),1,None)
                started=time.perf_counter();records=list(pool.collect(jobs));elapsed=time.perf_counter()-started
                results.append({'route':'shared batched accelerator','seconds':elapsed,'stats':pool.stats,
                                'completed':sum(r['status']=='completed' for r in records),
                                'decisions':sum(r['decisions'] for r in records),
                                'inference_calls':sum(r['farm']['inference_calls'] for r in records)})
            if any(r['completed']!=args.games for r in results):raise RuntimeError('Benchmark had incomplete games')
        report['selfplay']=results
        report['selfplay_speedup']=results[0]['seconds']/results[1]['seconds']
    report['status']='passed';atomic_json(args.output,report)
    return 0


if __name__=='__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    raise SystemExit(main())
