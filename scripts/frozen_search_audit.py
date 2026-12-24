"""CPU-only frozen-model search probes and fresh paired games; no run writes."""
import argparse
from concurrent.futures import ProcessPoolExecutor,as_completed
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib
import importlib
import json
import math
import multiprocessing as mp
from pathlib import Path
import secrets
import sys
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
_MODELS={}


def initialize_worker():
    import torch
    from scripts.track_elo import below_normal
    from riftbound_zero.search import verify_core_pin
    below_normal();torch.set_num_threads(1);torch.use_deterministic_algorithms(True);verify_core_pin()


def evaluator(info):
    from scripts.checkpoint_io import load_checkpoint,Evaluator
    from scripts.evaluate_strength import sha
    from scripts.track_elo import assert_current_source
    if info['sha256'] not in _MODELS:
        assert sha(info['path'])==info['sha256'];assert_current_source(info)
        model,_=load_checkpoint(info['path'],provenance=info['provenance'])
        _MODELS[info['sha256']]=Evaluator(model)
    return _MODELS[info['sha256']]


def class_prior(game,query):
    import numpy as np
    from riftlab_fastplay.choices import action_groups
    legal=game.legal();groups=action_groups(game)
    if len(groups)==1:return groups,np.asarray([1.])
    p,_,_=query(game.encode(game.to_move),legal,2);index={a:i for i,a in enumerate(legal)}
    mass=np.asarray([sum(p[index[a]] for a in group) for group in groups],np.float64)
    return groups,mass/mass.sum()


@dataclass
class RawResult:
    action:int
    def choose(self,rng,temperature=0.):
        if temperature!=0.:raise ValueError('Raw audit policy is greedy, not exploratory')
        return self.action


class ModeEvaluator:
    def __init__(self,query,budget):self.query=query;self.budget=budget
    def __call__(self,*args):return self.query(*args)


def mode_search(game,query,**kwargs):
    from riftlab_fastplay.search import search
    if query.budget==0:
        groups,prior=class_prior(game,query)
        return RawResult(groups[max(range(len(groups)),key=lambda i:prior[i])][0])
    kwargs['simulations']=query.budget;kwargs['need_value']=False
    return search(game,query,**kwargs)


def paired_game(job):
    import riftbound_zero.train as reference
    from riftlab_canonical.game import Game
    query=evaluator(job['model']);left=ModeEvaluator(query,job['a_budget']);right=ModeEvaluator(query,job['b_budget'])
    records=[]
    # The original episode supplies the same RNG consumption, terminal handling
    # and move loop as production. Patches are confined to this audit process.
    with patch.object(reference,'search',mode_search):
        for seat in (0,1):
            result=reference.episode(Game,left,seed=job['seed'],simulations=16,max_decisions=1600,
                temperature_decisions=0,network_seat=seat,opponent=right,game_config=job['model']['provenance']['game_config'])
            result.pop('samples',None);result['network_seat']=seat
            result['search_budgets']=[job['a_budget'] if p==seat else job['b_budget'] for p in (0,1)]
            if result['status']=='completed':
                game=Game(job['seed'],job['model']['provenance']['game_config'])
                for step in result['trace']:
                    assert game.to_move==step['player'] and step['action'] in game.legal()
                    assert list(game.step(step['action']))==step['chance']
                assert game.over and not game.aborted and game.result()==result['outcome']
                result.update(final_scores=game.scores,turns=game.turn)
            records.append(result)
    return {'kind':'pair','opponent':job['label'],'pair':job['pair'],'seed':job['seed'],
        'model_iteration':job['model']['iteration'],'a_budget':job['a_budget'],'b_budget':job['b_budget'],'games':records}


def instrumented_search(game,query,*,simulations,seed,selfplay=False,noise_fraction=.1,view_limit=8):
    """Observe the real search's root statistics without altering its answers."""
    import numpy as np
    from riftlab_canonical import search as canonical
    fast=importlib.import_module('riftlab_fastplay.search');core=fast.core_mcts
    original_features=canonical.features_of;original_backup=core.expand_and_backup
    current={};trees=[];depths=[];views=[];leaf_kinds={};root=game.to_move
    def features(leaf,viewer):
        current['leaf']=leaf;current['viewer']=viewer
        return original_features(leaf,viewer)
    def measured(x,legal,players=2):
        answer=query(x,legal,players);leaf=current.get('leaf');viewer=current.get('viewer')
        if leaf is not None:
            state=getattr(leaf,'game',leaf);decision=state.decision
            if decision:leaf_kinds[decision['kind']]=leaf_kinds.get(decision['kind'],0)+1
            if viewer!=root and decision and len(views)<view_limit:
                _,other,_=query(state.encode(root),[],2)
                views.append({'kind':decision['kind'],'mover_view_root_win':float(answer[1][1]),
                    'root_view_root_win':float(other[0]),'delta':float(other[0]-answer[1][1])})
        return answer
    def backup(*args,**kwargs):
        if not trees:trees.append(kwargs['tree'])
        depths.append(len(args[1]))
        return original_backup(*args,**kwargs)
    with patch.object(canonical,'features_of',features),patch.object(fast,'features_of',features),patch.object(core,'expand_and_backup',backup):
        result=fast.search(game,measured,simulations=simulations,seed=seed,selfplay=selfplay,
            noise_fraction=noise_fraction,need_value=False)
    row={'policy':result.class_policy.tolist(),'prior':result.class_priors.tolist(),
        'visits':result.class_visits.tolist(),'chosen':max(range(len(result.groups)),key=lambda i:(result.class_visits[i],result.class_priors[i])),
        'simulations':result.simulations,'elapsed_seconds':result.elapsed_seconds,'view_sensitivity':views,
        'leaf_kinds':leaf_kinds,'mean_evaluated_path_depth':float(np.mean(depths)) if depths else 0.}
    if trees:
        node=trees[0].root
        assert list(node.acts)==[group[0] for group in result.groups]
        np.testing.assert_array_equal(node.Nv,result.class_visits)
        row['value_sums']=list(node.W)
        row['root_value']=node.vec[node.player]
        row['cq03']=core.completed_q_policy(node.P0,node.Nv,node.W,node.vec[node.player],c_scale=.3)
    return row


def kl(p,q):
    import numpy as np
    p=np.asarray(p,np.float64);q=np.asarray(q,np.float64);keep=p>0
    return float(np.sum(p[keep]*(np.log(p[keep])-np.log(np.maximum(q[keep],1e-30)))))


def entropy(p):
    import numpy as np
    p=np.asarray(p,np.float64);return float(-np.sum(p[p>0]*np.log(p[p>0])))


def finite_mean(values):
    values=[float(v) for v in values if v is not None and math.isfinite(v)]
    return sum(values)/len(values) if values else None


def position_probe(job):
    import numpy as np
    game=job['game'];query=evaluator(job['model']);groups,prior=class_prior(game,query)
    conditions={}
    schedules=[('eval16',16,False,8),('train16_noise10',16,True,8),('eval64',64,False,4),('eval256_reference',256,False,4)]
    if len(groups)==1:schedules=[('forced16',16,False,1)]
    for label,budget,explore,repeats in schedules:
        conditions[label]=[instrumented_search(game,query,simulations=budget,
            seed=job['probe_seed']+r,selfplay=explore) for r in range(repeats)]
    summaries={}
    for label,rows in conditions.items():
        policies=np.asarray([r['policy'] for r in rows]);mean=policies.mean(0)
        summaries[label]={'target_variability':float(np.mean([kl(p,mean) for p in policies])),
            'mean_target_KL_from_prior':kl(mean,prior),'target_entropy':float(np.mean([entropy(p) for p in policies])),
            'unvisited_fraction':float(np.mean([np.mean(np.asarray(r['visits'])==0) for r in rows])),
            'unvisited_prior_mass':float(np.mean([sum(prior[i] for i,n in enumerate(r['visits']) if n==0) for r in rows])),
            'chooses_top_prior_fraction':float(np.mean([r['chosen']==int(np.argmax(prior)) for r in rows])),
            'greedy_mode_fraction':max(sum(r['chosen']==i for r in rows) for i in range(len(groups)))/len(rows),
            'root_prior_max_difference_from_observed_state':float(max(np.max(np.abs(np.asarray(r['prior'])-prior)) for r in rows)),
            'mean_evaluated_path_depth':float(np.mean([r['mean_evaluated_path_depth'] for r in rows])),
            'mean_elapsed_seconds':float(np.mean([r['elapsed_seconds'] for r in rows]))}
    if len(groups)>1:
        ref=conditions['eval256_reference'];counts=np.sum([r['visits'] for r in ref],axis=0)
        totals=np.sum([r['value_sums'] for r in ref],axis=0);q=np.divide(totals,counts,out=np.full(len(groups),np.nan),where=counts>0)
        ref_policy=np.mean([r['policy'] for r in ref],axis=0);ref_action=int(np.argmax(ref_policy))
        for label,rows in conditions.items():
            summaries[label]['mean_target_KL_from_reference_policy']=kl(np.mean([r['policy'] for r in rows],axis=0),ref_policy)
            gaps=[float(q[ref_action]-q[r['chosen']]) for r in rows if np.isfinite(q[ref_action]) and np.isfinite(q[r['chosen']])]
            summaries[label]['reference_preferred_action_value_gap']=float(np.mean(gaps)) if gaps else None
            summaries[label]['selected_reference_unvisited_fraction']=float(np.mean([not np.isfinite(q[r['chosen']]) for r in rows]))
    return {'kind':'position','case':job['case'],'model_iteration':job['model']['iteration'],
        'effective_choices':len(groups),'raw_choices':len(game.legal()),'prior':prior.tolist(),
        'prior_entropy':entropy(prior),'summaries':summaries,'searches':conditions}


def select_positions(run,iteration,config):
    from riftlab_canonical.game import Game
    from riftlab_fastplay.choices import action_groups
    from riftlab_stable.validation import holdout_seeds
    candidates=[]
    for i in range(iteration-2,iteration+1):
        reserved=holdout_seeds(config['training']['seed'],i,config['training']['games'],3)
        for line in (run/f'records/iter_{i:04d}.jsonl').read_text().splitlines():
            record=json.loads(line)
            if record['status']=='completed' and record['seed'] in reserved:candidates.append(record)
    candidates.sort(key=lambda r:hashlib.sha256(f"audit-game:{r['seed']}".encode()).digest())
    selected=[];wide=[]
    for record in candidates[:8]:
        game=Game(record['seed'],config['provenance']['game_config']);options=[];forced=[]
        for index,step in enumerate(record['trace']):
            groups=action_groups(game);kind=game.decision['kind']
            key=hashlib.sha256(f"search-quality-v1:{record['seed']}:{index}".encode()).digest()
            item=(key,index,kind,game.clone(),len(groups),len(game.legal()))
            if len(groups)>1:options.append(item)
            else:forced.append(item)
            assert game.to_move==step['player'] and list(game.step(step['action']))==step['chance']
        assert game.over and game.result()==record['outcome']
        chosen=[];kinds=set()
        for item in sorted(options,key=lambda x:x[0]):
            if item[2] not in kinds:chosen.append(item);kinds.add(item[2])
            if len(chosen)==4:break
        for item in sorted(options,key=lambda x:x[0]):
            if len(chosen)>=4:break
            if item[1] not in {x[1] for x in chosen}:chosen.append(item)
        def add(item,sample):
            _,index,kind,state,n,raw=item
            return {'seed':record['seed'],'decision':index,'decision_kind':kind,'sample':sample,
                'effective_choices':n,'raw_choices':raw},state
        selected.extend(add(x,'stratified') for x in chosen)
        if forced:
            item=min(forced,key=lambda x:(not(x[5]>1),x[0]))
            selected.append(add(item,'forced_control'))
        wide.extend(add(x,'wide_root') for x in options if x[4]>15 and x[1] not in {a[1] for a in chosen})
    wide.sort(key=lambda x:hashlib.sha256(f"wide:{x[0]['seed']}:{x[0]['decision']}".encode()).digest())
    return selected+wide[:8]


def dispatch(job):return paired_game(job) if job['kind']=='pair' else position_probe(job)


def main():
    import numpy as np
    from scripts.evaluate_strength import input_model,sha,summarize
    from scripts.farm_io import atomic_json
    from scripts.track_elo import below_normal
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-noise-016')
    parser.add_argument('--iteration',type=int,required=True)
    parser.add_argument('--actor',type=int,default=359)
    parser.add_argument('--pairs',type=int,default=16)
    parser.add_argument('--high-pairs',type=int,default=8)
    parser.add_argument('--workers',type=int,default=2)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();below_normal()
    if min(args.pairs,args.high_pairs,args.workers)<1:parser.error('Positive budgets required')
    run=args.run.resolve();config=json.loads((run/'config.json').read_text());folder=args.output.resolve();folder.mkdir(parents=True,exist_ok=False)
    for name in ('pairs','positions'):(folder/name).mkdir()
    models=[input_model(run/f'models/iter_{i:04d}.pt') for i in dict.fromkeys((args.iteration,args.actor))]
    seed=20_000_000_000_000_000+secrets.randbits(50)
    cases=select_positions(run,args.iteration,config)
    plan={'created':datetime.now(timezone.utc).isoformat(),'models':models,'run':run.name,
        'pair_seed_start':seed,'pairs_16_vs_raw':args.pairs,'pairs_64_vs_16':args.high_pairs,
        'workers':args.workers,'position_cases':[c for c,_ in cases],
        'limitations':['Position probes use previously reserved trajectories; they are not an untouched strength test.',
            'All strength games use fresh seeds, both seats, no exploratory root noise, greedy move selection.',
            '256-simulation reference values are model-based estimates, not ground truth or solved action values.',
            'Root-view sensitivity queries do not change the backed-up values; this critic was not trained on observer-only rows.',
            'Higher search budgets spend more compute; this is a search-lift test, not an equal-compute training comparison.'],
        'training_config_sha256':sha(run/'config.json'),'script_sha256':sha(__file__),'training_modified':False}
    atomic_json(folder/'plan.json',plan);games=[];positions=[];jobs=[];probes=[]
    for info in models:
        for index,(case,game) in enumerate(cases):
            probes.append({'kind':'position','model':info,'game':game,'case':case,'probe_seed':8_217_000+index*101})
    for a,b,n in [(16,0,args.pairs),(64,16,args.high_pairs)]:
        for pair in range(n):
            for info in models:
                jobs.append({'kind':'pair','model':info,'a_budget':a,'b_budget':b,'pair':pair,'seed':seed+pair,
                    'label':f"model{info['iteration']}: {a} vs {b}"})
    work=[]
    for index,job in enumerate(jobs):
        work.append(job)
        if index%2==0 and probes:work.append(probes.pop(0))
    work.extend(probes);planned_pairs=len(jobs)
    def save(status):
        results={}
        for label in sorted({r['opponent'] for r in games}):
            rows=[r for r in games if r['opponent']==label];n=args.high_pairs if rows[0]['a_budget']==64 else args.pairs
            item=summarize(rows,n,len(models)*2)[label]
            scores=np.asarray(item['pair_scores']);rng=np.random.default_rng(20261209)
            if len(scores):item['paired_seed_bootstrap95']=np.percentile(scores[rng.integers(0,len(scores),size=(12000,len(scores)))].mean(1),[2.5,97.5]).tolist()
            results[label]=item
        aggregate={}
        for info in models:
            chosen=[p for p in positions if p['model_iteration']==info['iteration'] and p['case']['sample']=='stratified']
            out={}
            for label in ('eval16','train16_noise10','eval64','eval256_reference'):
                rows=[p['summaries'][label] for p in chosen]
                if rows:out[label]={k:finite_mean([r[k] for r in rows]) for k in rows[0]}
            view=[v['delta'] for p in chosen for row in p['searches']['eval16'] for v in row['view_sensitivity']]
            aggregate[str(info['iteration'])]={'positions':len(chosen),'conditions':out,
                'mover_to_root_view_sensitivity':{'queries':len(view),'mean_signed_delta':float(np.mean(view)) if view else None,
                    'mean_absolute_delta':float(np.mean(np.abs(view))) if view else None}}
        result={'status':status,'pairs_completed':len(games),'planned_pairs':planned_pairs,'positions_completed':len(positions),
            'planned_positions':len(cases)*len(models),'results':results,'position_summary':aggregate,'plan':plan}
        atomic_json(folder/'summary.json',result);return result
    save('running');print(json.dumps({'models':[m['iteration'] for m in models],'fresh_games':2*planned_pairs,'position_cases':len(cases),'workers':args.workers}),flush=True)
    with ProcessPoolExecutor(args.workers,mp_context=mp.get_context('spawn'),initializer=initialize_worker) as pool:
        pending={pool.submit(dispatch,job):index for index,job in enumerate(work)}
        for future in as_completed(pending):
            row=future.result()
            if row['kind']=='pair':
                games.append(row);path=folder/'pairs'/f"model{row['model_iteration']}-{row['a_budget']}v{row['b_budget']}-pair{row['pair']:03d}.json"
            else:
                positions.append(row);c=row['case'];path=folder/'positions'/f"model{row['model_iteration']}-{c['seed']}-{c['decision']}.json"
            atomic_json(path,row);save('running')
            if (len(games)+len(positions))%12==0:print(json.dumps({'pairs':len(games),'positions':len(positions)}),flush=True)
    for info in models:assert sha(info['path'])==info['sha256']
    assert sha(run/'config.json')==plan['training_config_sha256']
    result=save('complete');print(json.dumps({'status':'complete','results':result['results'],'position_summary':result['position_summary']}),flush=True)


if __name__=='__main__':mp.freeze_support();main()
