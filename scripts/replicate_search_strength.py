"""Two predeclared frozen-checkpoint tests, without writing to a training run."""
import argparse
from concurrent.futures import ProcessPoolExecutor,as_completed
from datetime import datetime,timezone
import json
import multiprocessing as mp
from pathlib import Path
import secrets
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
_STOP=None
_PRIORITY=None


def lower_priority():
    import os
    if os.name!='nt':return None
    import ctypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetCurrentProcess.restype=ctypes.c_void_p
    kernel.SetPriorityClass.argtypes=(ctypes.c_void_p,ctypes.c_uint32)
    kernel.GetPriorityClass.argtypes=(ctypes.c_void_p,)
    handle=kernel.GetCurrentProcess();changed=bool(kernel.SetPriorityClass(handle,0x4000))
    return {'requested':'below normal','set_succeeded':changed,'class_code':int(kernel.GetPriorityClass(handle))}


def initialize(stop):
    global _STOP,_PRIORITY
    from scripts.frozen_search_audit import initialize_worker
    _STOP=stop;initialize_worker();_PRIORITY=lower_priority()


def play_pair(job):
    import riftbound_zero.train as reference
    from riftlab_canonical.game import Game
    from riftbound_zero.search import SearchDeadline
    from scripts.frozen_search_audit import evaluator,ModeEvaluator,mode_search
    from scripts.track_elo import assert_current_source
    from scripts.evaluate_strength import sha
    for info in (job['candidate'],job['opponent']):
        assert_current_source(info)
        if sha(info['path'])!=info['sha256']:raise ValueError('Frozen checkpoint changed')
    def checked(info):
        query=evaluator(info)
        def evaluate(*args):
            if _STOP is not None and _STOP.is_set():raise SearchDeadline('Standalone evaluation interrupted')
            return query(*args)
        return evaluate
    left=ModeEvaluator(checked(job['candidate']),job['a_budget'])
    right=ModeEvaluator(checked(job['opponent']),job['b_budget'])
    records=[]
    with patch.object(reference,'search',mode_search):
        for seat in (0,1):
            result=reference.episode(Game,left,seed=job['seed'],simulations=16,max_decisions=1600,
                temperature_decisions=0,network_seat=seat,opponent=right,
                game_config=job['candidate']['provenance']['game_config'])
            result.pop('samples',None);result['network_seat']=seat
            result['search_budgets']=[job['a_budget'] if p==seat else job['b_budget'] for p in (0,1)]
            result['checkpoint_iterations']=[job['candidate']['iteration'] if p==seat else job['opponent']['iteration'] for p in (0,1)]
            if result['status']=='completed':
                replay=Game(job['seed'],job['candidate']['provenance']['game_config'])
                for step in result['trace']:
                    if replay.to_move!=step['player'] or step['action'] not in replay.legal():raise ValueError('Illegal replay action')
                    if list(replay.step(step['action']))!=step['chance']:raise ValueError('Replay revelation mismatch')
                if not replay.over or replay.aborted or replay.result()!=result['outcome']:raise ValueError('Replay result mismatch')
                result.update(final_scores=replay.scores,turns=replay.turn,replay_verified=True)
            records.append(result)
    return {'opponent':job['label'],'stage':job['stage'],'pair':job['pair'],'seed':job['seed'],
        'candidate_iteration':job['candidate']['iteration'],'opponent_iteration':job['opponent']['iteration'],
        'a_budget':job['a_budget'],'b_budget':job['b_budget'],'games':records,'worker_priority':_PRIORITY}


def statistical_summary(records,pairs):
    import numpy as np
    from scripts.evaluate_strength import summarize
    from scripts.analyze_frozen_search_audit import paired_sign_test
    result=summarize(records,pairs,2)
    for label,value in result.items():
        scores=np.asarray(value['pair_scores']);rng=np.random.default_rng(20261209)
        value.update(paired_sign_test(scores.tolist()))
        value['bonferroni_two_comparison_sign_p']=min(1.,2*value['two_sided_sign_p'])
        value['paired_seed_bootstrap95']=np.percentile(
            scores[rng.integers(0,len(scores),size=(20000,len(scores)))].mean(1),[2.5,97.5]).tolist() if len(scores) else None
    return result


def main():
    import torch
    from scripts.evaluate_strength import input_model,sha
    from scripts.farm_io import atomic_json
    from scripts.track_elo import below_normal
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-noise-016')
    parser.add_argument('--iteration',type=int,default=778)
    parser.add_argument('--champion',type=int,default=359)
    parser.add_argument('--pairs',type=int,default=64)
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if min(args.pairs,args.workers)<1 or args.iteration==args.champion:parser.error('Positive budgets and distinct models required')
    below_normal();parent_priority=lower_priority();torch.set_num_threads(1)
    run=args.run.resolve();config_sha=sha(run/'config.json');start=json.loads((run/'summary.json').read_text())['latest_iteration']
    candidate=input_model(run/f'models/iter_{args.iteration:04d}.pt');champion=input_model(run/f'models/iter_{args.champion:04d}.pt')
    if candidate['provenance']!=champion['provenance']:raise ValueError('Different frozen game/training provenance')
    stages=[{'stage':'search_replication','label':f"{args.iteration}: 64 vs 16 simulations",'opponent':candidate,'a_budget':64,'b_budget':16},
            {'stage':'champion_comparison','label':f"{args.iteration} vs {args.champion}: both 64 simulations",'opponent':champion,'a_budget':64,'b_budget':64}]
    seed=30_000_000_000_000_000+secrets.randbits(50)
    folder=args.output.resolve()
    if not args.resume:folder.mkdir(parents=True,exist_ok=False);(folder/'pairs').mkdir()
    plan={'created':datetime.now(timezone.utc).isoformat(),'candidate':candidate,'champion':champion,
        'pairs_per_stage':args.pairs,'planned_games':4*args.pairs,'workers':args.workers,
        'stage_order':[stage['stage'] for stage in stages],'stages':stages,
        'stage_seed_starts':{stage['stage']:seed+i*1_000_000 for i,stage in enumerate(stages)},
        'protocol':{'search':'unchanged production fastplay PUCT','temperature':0,'root_noise':False,
            'max_decisions':1600,'both_seats_per_seed':True,'fresh_disjoint_seeds_per_stage':True,
            'fixed_sample_size_no_early_success_stopping':True,'cpu_only':True,'priority':'below normal'},
        'training_config_sha256':config_sha,'training_iteration_at_start':start,
        'script_sha256':sha(__file__),'search_dispatch_source_sha256':sha(ROOT/'scripts/frozen_search_audit.py'),
        'training_changes_applied':False,'elo_changes_applied':False,
        'limitations':['These are frozen checkpoint 778 tests, not an evaluation of later ongoing learner checkpoints.',
            'The champion comparison uses 64 simulations on both sides and is separate from the live 16-simulation Elo ladder.',
            'Seed pairs, not individual seat games, are the sampling units. Bootstrap intervals are pointwise; conservative simultaneous bounds and Bonferroni sign tests cover both comparisons.',
            'Only fully completed pairs contribute strength scores. All failed, capped or aborted games remain reported.',
            'No score from the earlier exploratory audit is pooled into this independent replication.']}
    if args.resume:
        saved=json.loads((folder/'plan.json').read_text())
        for key in ('candidate','champion','pairs_per_stage','workers','stages','training_config_sha256','search_dispatch_source_sha256'):
            if saved[key]!=plan[key]:raise ValueError(f'Resume changes frozen protocol: {key}')
        saved.setdefault('resume_history',[]).append({'at':datetime.now(timezone.utc).isoformat(),
            'script_sha256':sha(__file__),'reason':'Resume identical planned seeds and persisted pairs; native JSON scalar reporting fix and typed Windows priority call.'})
        plan=saved
    atomic_json(folder/'plan.json',plan);records=[]
    completed_ids=set()
    for path in sorted((folder/'pairs').glob('*.json')):
        record=json.loads(path.read_text());stage=next(s for s in stages if s['stage']==record['stage'])
        if not 0<=record['pair']<args.pairs:raise ValueError('Unexpected persisted pair number')
        if record['seed']!=plan['stage_seed_starts'][record['stage']]+record['pair']:raise ValueError('Persisted seed mismatch')
        expected=(candidate['iteration'],stage['opponent']['iteration'],stage['a_budget'],stage['b_budget'],stage['label'])
        actual=tuple(record[k] for k in ('candidate_iteration','opponent_iteration','a_budget','b_budget','opponent'))
        if actual!=expected:raise ValueError('Persisted pair uses a different comparison')
        key=(record['stage'],record['pair'])
        if key in completed_ids:raise ValueError('Duplicate saved pair')
        completed_ids.add(key);records.append(record)
    def save(status,active_stage=None,**extra):
        result={'status':status,'at':datetime.now(timezone.utc).isoformat(),'active_stage':active_stage,
            'pairs_completed':len(records),'planned_pairs':2*args.pairs,
            'results':statistical_summary(sorted(records,key=lambda r:(r['stage'],r['pair'])),args.pairs),
            'parent_priority':parent_priority,'plan':plan,**extra}
        atomic_json(folder/'summary.json',result);return result
    print(json.dumps({'status':'started','planned_games':4*args.pairs,'pairs_per_stage':args.pairs,'workers':args.workers,'output':str(folder)}),flush=True)
    save('running',stages[0]['stage']);context=mp.get_context('spawn');stop=context.Event()
    try:
        with ProcessPoolExecutor(args.workers,mp_context=context,initializer=initialize,initargs=(stop,)) as pool:
            try:
                for stage in stages:
                    result=save('running',stage['stage']);pending={}
                    for pair in range(args.pairs):
                        if (stage['stage'],pair) in completed_ids:continue
                        job={**stage,'candidate':candidate,'pair':pair,'seed':plan['stage_seed_starts'][stage['stage']]+pair}
                        pending[pool.submit(play_pair,job)]=folder/'pairs'/f"{stage['stage']}-{pair:03d}.json"
                    completed=sum(r['stage']==stage['stage'] for r in records)
                    for future in as_completed(pending):
                        record=future.result();atomic_json(pending[future],record);records.append(record);completed+=1
                        result=save('running',stage['stage'])
                        if completed%8==0:print(json.dumps({'stage':stage['stage'],'completed_pairs':completed,'planned_pairs':args.pairs,
                            'results':{k:{x:v[x] for x in ('wins','losses','draws','failed','capped')} for k,v in result['results'].items()}}),flush=True)
                    print(json.dumps({'stage':stage['stage'],'status':'complete','results':result['results'][stage['label']]}),flush=True)
            except BaseException:
                stop.set()
                for future in pending:future.cancel()
                raise
    except BaseException:
        save('interrupted');raise
    for info in (candidate,champion):
        if input_model(info['path'])!=info:raise ValueError('Checkpoint or source changed during evaluation')
    if sha(run/'config.json')!=config_sha:raise ValueError('Training configuration changed during evaluation')
    result=save('complete',checks={'source_config_and_checkpoint_hashes_unchanged':True,
        'training_iteration_at_end':json.loads((run/'summary.json').read_text())['latest_iteration']})
    print(json.dumps({'status':'complete','results':result['results'],'checks':result['checks']}),flush=True)


if __name__=='__main__':mp.freeze_support();main()
