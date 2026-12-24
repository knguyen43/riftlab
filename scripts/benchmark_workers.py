"""Matched 12/16-worker self-play benchmark with automatic trainer restart."""
import argparse
from collections import Counter
from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime,timezone
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def warm_worker(job,barrier):
    from riftlab_farm.pool import _play
    manifest=_play(job)
    if not manifest:raise ValueError('Warm-up worker returned no manifest')
    barrier.wait(timeout=120)
    return os.getpid()


def choose_workers(rows):
    totals={n:sum(r['seconds'] for r in rows if r['workers']==n) for n in (12,16)}
    counts=Counter(r['workers'] for r in rows)
    if counts!={12:2,16:2}:raise ValueError('Both worker counts need two matched measured batches')
    if any(r['completed_games']!=16 or r['cached_games'] for r in rows):raise ValueError('Incomplete or cached benchmark batch')
    winner=min((12,16),key=lambda n:(totals[n],n))
    return {'selected_workers':winner,'measured_seconds':totals,
        'speedup_16_over_12':totals[12]/totals[16],
        'percent_wall_time_saved_by_16':100*(totals[12]-totals[16])/totals[12]}


def update_launcher(workers):
    path=ROOT/'train-gpu.cmd';text=path.read_text()
    pattern=r'(?m)^("\.venv-directml\\Scripts\\python\.exe" scripts\\train_search32\.py)(?: --workers (?:12|16))? %\*\s*$'
    changed,count=re.subn(pattern,lambda m:f'{m[1]} --workers {workers} %*',text)
    if count!=1:raise ValueError('Training launcher changed; refusing an ambiguous replacement')
    path.write_text(changed.rstrip()+'\n')


def restart_trainer(run,output,workers):
    from scripts.farm_io import atomic_json
    update_launcher(workers)
    stdout=run/f'trainer.workers-{output.name}.stdout.log';stderr=run/f'trainer.workers-{output.name}.stderr.log'
    flags=(subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP) if os.name=='nt' else 0
    with stdout.open('ab') as out,stderr.open('ab') as err:
        process=subprocess.Popen([sys.executable,'-u',str(ROOT/'scripts/train_search32.py'),'--run',str(run),'--workers',str(workers)],
            cwd=ROOT,stdout=out,stderr=err,creationflags=flags)
    receipt=json.loads((run/'resume-latest.json').read_text(encoding='utf-8-sig'))
    receipt.update(at=datetime.now(timezone.utc).isoformat(),trainer_pid=process.pid,selfplay_workers=workers,
        trainer_stdout=str(stdout),trainer_stderr=str(stderr),worker_benchmark=str(output),
        resumed_from_checkpoint=json.loads((run/'summary.json').read_text())['latest_iteration'])
    atomic_json(run/'resume-latest.json',receipt)
    return {'pid':process.pid,'workers':workers,'stdout':str(stdout),'stderr':str(stderr)}


def elo_status(run):
    path=run/'elo/tracker.json'
    return json.loads(path.read_text()) if path.exists() else None


def main():
    import torch
    from scripts.farm_io import atomic_json
    from scripts.train_headless import run_lock
    from scripts.evaluate_strength import input_model,sha
    from scripts.checkpoint_io import load_checkpoint
    from scripts.search_budget import verify_launcher
    from riftbound_zero.train import TrainingConfig
    from riftlab_stable.champion import read_champion,checkpoint
    from riftlab_stable.runtime import Settings as BaseSettings
    from riftlab_adaptive.runtime import Settings
    from riftlab_noise.runtime import activated
    from riftlab_noise.pool import NoisePool
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-search32-017')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--apply',action='store_true',help='Select the faster pool and resume continuous training')
    args=parser.parse_args();run=args.run.resolve();output=args.output.resolve();output.mkdir(parents=True,exist_ok=False)
    torch.set_num_threads(1);torch.use_deterministic_algorithms(True)
    rows=[];decision=None;resumed=None;cancelled=False;owned=False;resume_allowed=False;original_workers=12
    def status(phase,**extra):
        value={'phase':phase,'at':datetime.now(timezone.utc).isoformat(),'pid':os.getpid(),
            'run':str(run),'output':str(output),'rows':rows,**extra}
        atomic_json(output/'status.json',value)
        if owned:atomic_json(run/'worker-benchmark.json',value)
        print(json.dumps({'phase':phase,**extra}),flush=True)
    def check_cancel():
        if (output/'CANCEL').exists():raise KeyboardInterrupt('Benchmark cancellation requested')
    try:
        with run_lock(run.parent/('.'+run.name+'-worker-benchmark')):
            owned=True
            status('waiting_for_saved_boundary')
            marker=f'worker benchmark: {output.name}'
            if not (run/'STOP').exists():(run/'STOP').write_text(marker)
            while True:
                check_cancel();locks=ExitStack()
                try:
                    locks.enter_context(run_lock(run.parent/('.'+run.name+'-launcher')))
                    locks.enter_context(run_lock(run))
                    break
                except RuntimeError:
                    locks.close();time.sleep(2)
            with locks:
                if (run/'STOP').exists():
                    text=(run/'STOP').read_text().strip()
                    if text==marker or text.startswith('Pause at saved boundary for controlled 12-versus-16'):(run/'STOP').unlink()
                    else:raise KeyboardInterrupt('A separate training stop request is present')
                config=json.loads((run/'config.json').read_text());verify_launcher(config,32)
                summary=json.loads((run/'summary.json').read_text());latest=summary['latest_iteration']
                if summary['status']!='complete':raise ValueError('Trainer did not stop at a committed boundary')
                original_workers=summary.get('farm',{}).get('workers',12);resume_allowed=True
                manifest=read_champion(run);actor_path=checkpoint(run,manifest);info=input_model(actor_path)
                model,_=load_checkpoint(actor_path,provenance=config['provenance'])
                frozen=output/'frozen-run';(frozen/'models').mkdir(parents=True)
                import shutil
                shutil.copy2(actor_path,frozen/'models'/actor_path.name);atomic_json(frozen/'champion.json',manifest)
                if sha(frozen/'models'/actor_path.name)!=info['sha256']:raise ValueError('Frozen actor copy differs')
                cfg=TrainingConfig(**config['training'],iterations=latest+1,time_limit=sys.float_info.max)
                if cfg.games!=16 or cfg.simulations!=32:raise ValueError('This benchmark expects 16 games at 32 simulations')
                base=BaseSettings(**config['provenance']['stability']['settings']);settings=Settings(**config['provenance']['adaptive']['settings'])
                execution=config['provenance']['acceleration']['execution'];fraction=config['provenance']['selfplay_noise']['fraction']
                order=[(12,0),(16,0),(16,1),(12,1)];iterations=[latest-1,latest]
                plan={'actor':info,'source_latest_checkpoint':latest,'config_sha256':sha(run/'config.json'),
                    'script_sha256':sha(__file__),'order':order,'seed_iterations':iterations,'training':config['training'],
                    'elo_workers':2,'scope':'Two paired 16-game batches per count; ABBA order; per-pool 8-decision barrier warm-up excluded; production GPU inference and replay validation.',
                    'timing':'Complete self-play batch including job preparation, GPU inference, result I/O, replay validation and loading rows; excludes worker warm-up and pool shutdown.',
                    'training_data_imported':False,'automatic_resume':args.apply}
                atomic_json(output/'plan.json',plan)
                context=mp.get_context('spawn')
                with context.Manager() as manager,activated(execution,base,settings,noise_fraction=fraction):
                    for trial,(workers,block) in enumerate(order):
                        check_cancel();folder=output/f'trial-{trial}-{workers}';folder.mkdir()
                        before=elo_status(run);status('warming_workers',trial=trial,workers=workers,block=block)
                        with NoisePool(workers,cfg.torch_threads,execution,base,settings,frozen,noise_fraction=fraction) as pool:
                            warm=replace(cfg,games=workers,max_decisions=8,seed=cfg.seed+1_000_000_000_000)
                            jobs=pool.jobs(folder/'warmup',model,warm,'riftlab_canonical.game',config['provenance']['game_config'],config['provenance'],1,None)
                            barrier=manager.Barrier(workers);futures=[pool.executor.submit(warm_worker,j,barrier) for j in jobs]
                            pids=[f.result() for f in futures]
                            if len(set(pids))!=workers:raise ValueError('Not every worker completed warm-up')
                            check_cancel();status('measuring',trial=trial,workers=workers,block=block)
                            started=time.perf_counter()
                            jobs=pool.jobs(folder/'measured',model,cfg,'riftlab_canonical.game',config['provenance']['game_config'],config['provenance'],iterations[block],None)
                            results=list(pool.collect(jobs,progress=lambda *a:check_cancel()))
                            elapsed=time.perf_counter()-started;stats=dict(pool.stats)
                            records=[{k:v for k,v in result.items() if k!='samples'} for result in results]
                            if any(r['status']!='completed' for r in records):raise ValueError('A measured game did not finish')
                            if any(r['selfplay_root_noise_fraction']!=fraction for r in records):raise ValueError('Exploration profile changed')
                            for result in results:
                                if len(result['samples'])!=len(result['trace']):raise ValueError('Missing measured training rows')
                            del results
                            atomic_json(folder/'records.json',records)
                            trace_hashes={str(r['seed']):hashlib.sha256(json.dumps([r['trace'],r['outcome']],sort_keys=True).encode()).hexdigest() for r in records}
                            row={'trial':trial,'workers':workers,'block':block,'seconds':elapsed,'completed_games':len(records),
                                'cached_games':stats['cached_games'],'decisions':sum(r['decisions'] for r in records),
                                'performed_simulations':sum(r['fastplay']['performed_simulations'] for r in records),
                                'trace_hashes':trace_hashes,'pool':stats,'elo_before':before,'elo_after':elo_status(run)}
                        rows.append(row);atomic_json(folder/'summary.json',row)
                        status('batch_complete',trial=trial,workers=workers,seconds=elapsed)
                decision=choose_workers(rows)
                consistency={}
                for block in (0,1):
                    pair=[r for r in rows if r['block']==block];left,right=pair
                    consistency[str(block)]={'same_seeds':set(left['trace_hashes'])==set(right['trace_hashes']),
                        'identical_game_traces':sum(left['trace_hashes'][s]==right['trace_hashes'].get(s) for s in left['trace_hashes']),
                        'games':16,'simulation_counts':[r['performed_simulations'] for r in pair]}
                if sha(run/'config.json')!=plan['config_sha256'] or sha(actor_path)!=info['sha256']:raise ValueError('Source settings/model changed')
                decision.update(status='complete',comparisons=consistency,rows=rows,plan=plan)
                atomic_json(output/'summary.json',decision);atomic_json(run/'worker-choice.json',decision)
    except KeyboardInterrupt:
        cancelled=True;status('cancelled');raise
    except BaseException:
        atomic_json(output/'error.json',{'error':traceback.format_exc()})
        status('error',error=traceback.format_exc());raise
    finally:
        if args.apply and resume_allowed and not cancelled and not (output/'CANCEL').exists() and not (run/'STOP').exists():
            workers=decision['selected_workers'] if decision else original_workers
            resumed=restart_trainer(run,output,workers)
            status('training_resumed',selected_workers=workers,trainer=resumed,benchmark_passed=decision is not None)
    if decision:print(json.dumps({'decision':decision['selected_workers'],'timings':decision['measured_seconds'],'trainer':resumed}),flush=True)


if __name__=='__main__':
    mp.freeze_support();main()
