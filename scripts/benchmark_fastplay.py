"""Read-only, one-thread decision benchmark against frozen self-play positions."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    import numpy as np
    import torch
    from scripts.checkpoint_io import load_checkpoint,Evaluator
    from scripts.track_elo import below_normal
    from riftlab_canonical.game import Game
    from riftlab_canonical.search import search as old_search
    from riftlab_fastplay.search import search as new_search
    from riftlab_fastplay.choices import action_groups
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-selection-012')
    parser.add_argument('--iteration',type=int)
    parser.add_argument('--games',type=int,default=4)
    parser.add_argument('--positions',type=int,default=60)
    parser.add_argument('--simulations',type=int,default=16)
    parser.add_argument('--output',type=Path,default=ROOT/'research/fastplay-benchmark.json')
    args=parser.parse_args()
    if min(args.games,args.positions,args.simulations)<1:parser.error('Counts must be positive')
    below_normal();torch.set_num_threads(1)
    run=args.run.resolve();cfg=json.loads((run/'config.json').read_text(encoding='utf-8'))
    summary=json.loads((run/'summary.json').read_text(encoding='utf-8'));iteration=args.iteration or summary['latest_iteration']
    checkpoint=run/f'models/iter_{iteration:04d}.pt';model,_=load_checkpoint(checkpoint,provenance=cfg['provenance'])
    evaluator=Evaluator(model)
    records=[json.loads(x) for x in (run/f'records/iter_{iteration:04d}.jsonl').read_text(encoding='utf-8').splitlines()]
    records=[r for r in records if r['status']=='completed'][:args.games]
    candidates=defaultdict(list)
    # Hash sampling keeps the sample repeatable without privileging early-game states.
    for r in records:
        g=Game(r['seed'],cfg['provenance']['game_config'])
        for index,step in enumerate(r['trace']):
            bucket='forced' if len(g.legal())==1 else 'payment' if g.decision['kind']=='payment' else 'branching'
            key=hashlib.sha256(f'fastplay-benchmark:{r["seed"]}:{index}'.encode()).hexdigest()
            candidates[bucket].append((key,r['seed'],index))
            if list(g.step(step['action']))!=step['chance']:raise ValueError('Recorded chance differs')
    quota=max(1,args.positions//3);selected=[]
    for bucket in ('forced','payment','branching'):
        chosen=sorted(candidates[bucket])[:quota];selected.extend((seed,index,bucket) for _,seed,index in chosen)
    leftovers=sorted((key,seed,index,bucket) for bucket,items in candidates.items() for key,seed,index in items
                     if (seed,index,bucket) not in selected)
    selected.extend((seed,index,bucket) for _,seed,index,bucket in leftovers[:max(0,args.positions-len(selected))])
    selected=selected[:args.positions];wanted={(seed,index):bucket for seed,index,bucket in selected}
    positions=[]
    for r in records:
        g=Game(r['seed'],cfg['provenance']['game_config'])
        for index,step in enumerate(r['trace']):
            if (r['seed'],index) in wanted:
                positions.append((g.clone(),r['seed'],index,wanted[r['seed'],index]))
            if list(g.step(step['action']))!=step['chance']:raise ValueError('Recorded replay differs')
    class Count:
        def __init__(self):self.calls=0
        def __call__(self,*a):self.calls+=1;return evaluator(*a)
    # Initialize PyTorch allocation paths before measuring either implementation.
    if positions:old_search(positions[0][0],Count(),simulations=1,seed=1)
    result={'scope':f'Read-only CPU decision benchmark; one torch thread, below-normal priority. Original and optimized {args.simulations}-simulation search on identical frozen recorded states. Optimized self-play calls need_value=False. No claim of stronger play or full-game/wall-clock farm speedup.',
        'source_run':str(run),'source_iteration':iteration,'checkpoint_sha256':hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        'simulations':args.simulations,'record_games':len(records),'planned_positions':args.positions,'positions':[]}
    for number,(g,seed,index,bucket) in enumerate(positions):
        row={'source_seed':seed,'decision_index':index,'kind':g.decision['kind'],'bucket':bucket,
             'legal_actions':len(g.legal()),'effective_actions':len(action_groups(g))}
        for name in (('old','optimized') if number%2==0 else ('optimized','old')):
            counter=Count();start=time.perf_counter()
            r=(old_search(g,counter,simulations=args.simulations,seed=seed+index,selfplay=True) if name=='old' else
               new_search(g,counter,simulations=args.simulations,seed=seed+index,selfplay=True,need_value=False))
            elapsed=time.perf_counter()-start
            if tuple(r.actions)!=tuple(g.legal()) or not np.isfinite(r.policy).all() or (r.policy<0).any() or abs(float(r.policy.sum())-1)>1e-5:
                raise ValueError('Decision returned invalid raw legal policy')
            move=r.choose(np.random.default_rng(seed+index),1.)
            if move not in g.legal():raise ValueError('Decision returned an illegal action')
            row[name]={'seconds':elapsed,'network_calls':counter.calls,'chosen_action':move,'simulations':r.simulations}
        result['positions'].append(row)
    def summarize(rows):
        old=sum(r['old']['seconds'] for r in rows);new=sum(r['optimized']['seconds'] for r in rows)
        return {'positions':len(rows),'old_seconds':old,'optimized_seconds':new,'speedup':old/new if new else None,
                'old_network_calls':sum(r['old']['network_calls'] for r in rows),
                'optimized_network_calls':sum(r['optimized']['network_calls'] for r in rows)}
    result['summary']=summarize(result['positions'])
    result['by_bucket']={k:summarize([r for r in result['positions'] if r['bucket']==k]) for k in ('forced','payment','branching')}
    result['status']='passed';args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'output':str(args.output),'summary':result['summary'],'by_bucket':result['by_bucket']}))


if __name__=='__main__':main()
