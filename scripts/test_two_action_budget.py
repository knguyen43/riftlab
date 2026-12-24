"""Frozen-policy speed crossover and seat-paired search strength test, outside Elo."""
from contextlib import ExitStack
from dataclasses import replace
from collections import Counter
from concurrent.futures import as_completed
from functools import partial
import json, math, multiprocessing as mp, os, statistics, sys, tempfile, time
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import benchmark_observation as bench
from scripts import benchmark_rune_scan as rune
from scripts.two_action_budget import search_with_budget
from scripts.farm_io import atomic_json
from scripts.elo_ladder import file_sha
from scripts.checkpoint_io import load_checkpoint
from scripts.train_headless import run_lock
from riftbound_zero import train
from riftlab_canonical.game import Game
from riftlab_farm import pool as farm

OUT=ROOT/'research/two-action-16-vs-32'
COUNTS=Counter()
_original=None
_mode='reference'
_seat=0
PAIRS=64

def routed_search(game,evaluator,**kwargs):
    adaptive=_mode=='adaptive' or (_mode=='match' and game.to_move==_seat)
    return search_with_budget(_original,game,evaluator,adaptive=adaptive,counts=COUNTS,**kwargs)

def switch(route,barrier):
    global _original,_mode
    if _original is None:
        _original=train.search
    _mode=route
    train.search=routed_search
    return rune.switch_route('optimized',barrier)

def observed(job):
    COUNTS.clear()
    result=bench.control.observed_job(job)
    atomic_json(Path(job['folder'])/'budgets.json',dict(COUNTS))
    return result

def match(seed,seat,config):
    global _seat
    _seat=seat
    COUNTS.clear()
    evaluator=farm.Evaluator(farm._MODEL)
    result=train.episode(Game,evaluator,seed=seed,simulations=32,max_decisions=config['training']['max_decisions'],
            temperature_decisions=0,network_seat=seat,opponent=evaluator,game_config=config['provenance']['game_config'])
    if result['status']!='completed':
        raise ValueError(f"Incomplete strength game {seed}/{seat}: {result['status']}")
    board=Game(seed=seed,config=config['provenance']['game_config'])
    for step in result['trace']:
        if board.to_move!=step['player'] or list(board.step(step['action']))!=step['chance']:
            raise ValueError('Strength game replay failed')
    if not board.over or list(board.result())!=result['outcome']:
        raise ValueError('Invalid match outcome')
    row=dict(seed=seed,seat=seat,score=result['outcome'][seat],decisions=result['decisions'],budgets=dict(COUNTS))
    atomic_json(OUT/'games'/f'{seed}-{seat}.json',{**row,'trace':result['trace'],'outcome':result['outcome']})
    return row

def strength_summary(games):
    pairs={}
    for g in games:
        seats=pairs.setdefault(g['seed'],{})
        if g['seat'] in seats: raise ValueError('Duplicate strength seat')
        seats[g['seat']]=g['score']
    if len(pairs)!=PAIRS or any(set(seats)!={0,1} for seats in pairs.values()):
        raise ValueError('Missing strength pair')
    values=[statistics.mean(s.values()) for s in pairs.values()]
    score=statistics.mean(values)
    # One-sided paired t interval, df=63; if all pair scores coincide use an exact conservative bound.
    lower=score-1.6694*statistics.stdev(values)/math.sqrt(PAIRS) if len(set(values))>1 else score*(.05**(1/PAIRS))
    return dict(pairs=PAIRS,games=len(games),score=score,lower95=max(0,lower),
                wins=sum(g['score']==1 for g in games),draws=sum(g['score']==.5 for g in games),
                losses=sum(g['score']==0 for g in games),pass_strength=lower>.45)

def main():
    run=bench.RUN.resolve()
    OUT.mkdir(exist_ok=False)
    (OUT/'games').mkdir()
    bench.torch.set_num_threads(1)
    bench.torch.use_deterministic_algorithms(True)
    with ExitStack() as stack:
        for lock in (run_lock(run.parent/('.'+run.name+'-launcher')),run_lock(run),bench.ladder_lock(run)):
            stack.enter_context(lock)
        config=json.loads((run/'config.json').read_text())
        summary=json.loads((run/'summary.json').read_text())
        if summary['status']!='complete' or not (run/'quick-fourth-ready.json').exists():raise ValueError('Cadence boundary required')
        boundary=summary['latest_iteration']
        prov=config['provenance']; gc=prov['game_config']; execution=prov['acceleration']['execution']
        base,settings=bench.Base(**prov['stability']['settings']),bench.Settings(**prov['adaptive']['settings'])
        noise=prov['selfplay_noise']['fraction']
        cfg=bench.TrainingConfig(**config['training'],iterations=1,time_limit=sys.float_info.max)
        champion=bench.read_champion(run); checkpoint=bench.checkpoint(run,champion)
        model,_=load_checkpoint(checkpoint,provenance=prov)
        report=dict(boundary=boundary,champion=champion['iteration'],weights=file_sha(checkpoint),config_sha256=file_sha(run/'config.json'),
                    budget_source_sha256=file_sha(ROOT/'scripts/two_action_budget.py'),trials=[],pairs_planned=PAIRS,
                    gate='Both batches faster, comparable calibration (15%), pooled throughput in decisions/sec higher, paired one-sided 95% lower score bound > 0.45')
        atomic_json(OUT/'plan.json',report)
        stack.enter_context(bench.activated(execution,base,settings,noise_fraction=noise))
        manager=stack.enter_context(mp.get_context('spawn').Manager())
        pool=stack.enter_context(bench.CpuNoisePool(16,cfg.torch_threads,execution,base,settings,run,noise_fraction=noise))
        tmp=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=run.parent,prefix='budget-speed-')))
        def setroute(route):
            barrier=manager.Barrier(16)
            futures=[pool.executor.submit(switch,route,barrier) for _ in range(16)]
            return {f.result() for f in futures}
        pids=setroute('reference')
        warm=pool.jobs(tmp/'warm',model,replace(cfg,games=16,max_decisions=96),bench.game.__name__,gc,prov,4_000_000,None)
        barrier=manager.Barrier(16)
        fs=[pool.executor.submit(bench.warm_worker,j,barrier) for j in warm]
        if len(pids)!=16 or {f.result() for f in fs}!=pids:raise ValueError('Warmup worker mismatch')
        for block,route in [(0,'reference'),(0,'adaptive'),(1,'adaptive'),(1,'reference')]:
            if setroute(route)!=pids:raise ValueError('Worker pool changed')
            start=time.perf_counter()
            jobs=pool.jobs(tmp/f'{block}-{route}',model,cfg,bench.game.__name__,gc,prov,2_000_000+boundary+block,None)
            with patch.object(farm,'_play',observed):
                records=list(pool.collect(jobs))
            elapsed=time.perf_counter()-start
            if len(records)!=32 or pool.stats['cached_games'] or any(r['status']!='completed' for r in records):
                raise ValueError('Incomplete speed batch')
            budgets=Counter(); samples=[]
            for j,r in zip(jobs,records):
                if j['seed']!=r['seed'] or len(r['samples'])!=r['decisions']:raise ValueError('Bad self-play data')
                folder=Path(j['folder'])
                budgets.update(json.loads((folder/'budgets.json').read_text()))
                d=json.loads((folder/'control.json').read_text()); samples.extend([d['before'],d['after']])
            decisions=sum(r['decisions'] for r in records)
            if sum(budgets.values())!=decisions or (budgets['16']>0)!=(route=='adaptive'):raise ValueError('Budget accounting differs')
            row=dict(block=block,route=route,seconds=elapsed,decisions=decisions,budgets=dict(budgets),
                     seeds=[r['seed'] for r in records],probe_wall=statistics.median(s[0] for s in samples),
                     probe_cpu=statistics.median(s[1] for s in samples))
            report['trials'].append(row); del records
            atomic_json(OUT/'progress.json',report); print(block,route,elapsed,decisions,flush=True)
        passed=True
        for block in (0,1):
            pair={t['route']:t for t in report['trials'] if t['block']==block}
            a,b=pair['reference'],pair['adaptive']
            passed &= a['seeds']==b['seeds'] and b['seconds']<a['seconds'] and all(bench.control.matched(a[k],b[k]) for k in ('probe_wall','probe_cpu'))
        def rate(route):
            rows=[t for t in report['trials'] if t['route']==route]
            return sum(t['decisions'] for t in rows)/sum(t['seconds'] for t in rows)
        report['pass_speed']=bool(passed and rate('adaptive')>rate('reference'))
        if setroute('match')!=pids:raise ValueError('Strength workers changed')
        games=[]
        futures=[pool.executor.submit(match,8_173_450_000+i,seat,config) for i in range(PAIRS) for seat in (0,1)]
        for future in as_completed(futures):
            games.append(future.result())
            if len(games)%16==0:
                report['strength_games_completed']=len(games)
                atomic_json(OUT/'progress.json',report); print('strength',len(games),flush=True)
        report['strength']=strength_summary(games)
        report['deploy']=report['pass_speed'] and report['strength']['pass_strength']
        atomic_json(OUT/'result.json',report);print(report['strength'],report['deploy'],flush=True)

if __name__=='__main__':
    mp.freeze_support();main()
