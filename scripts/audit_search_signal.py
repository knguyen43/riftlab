"""Read-only search/target diagnostics on frozen recorded Irelia positions."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def probe(game,evaluator,budget,seed,noisy):
    import numpy as np
    from riftbound_zero.search import core_mcts,_Horizon,features_of
    rng=random.Random(seed);noise_rng=np.random.default_rng(seed)
    tree=core_mcts.Tree(_Horizon(game,1024,None),redet=True,rng=rng)
    depths=[];steps=[];terminal=0
    for _ in range(budget):
        request=core_mcts.simulate(tree,rng,1.5,chance_k=0,margin_w=0.)
        if request is None:terminal+=1;continue
        node,leaf,path=request;depths.append(len(path));steps.append(leaf.steps)
        priors,value,margin=[np.asarray(x,dtype=np.float64) for x in evaluator(features_of(leaf,node.player),list(node.acts),2)]
        if len(priors):priors/=priors.sum()
        core_mcts.expand_and_backup(node,path,priors.tolist(),value.tolist(),margin.tolist(),2,tree=tree)
        if node is tree.root and noisy and len(node.acts)>1:core_mcts.add_noise(node,.3,.25,noise_rng)
    root=tree.root;pi=np.asarray(core_mcts.visits_target(root));prior=np.asarray(root.P0);visits=np.asarray(root.Nv)
    tied=np.flatnonzero(visits==visits.max());prior_tie_winner=int(tied[np.argmax(prior[tied])])
    return {'legal':len(root.acts),'visits':visits.tolist(),'policy':pi.tolist(),'walks':int(visits.sum()),
        'top_visit_tie':len(tied)>1,'tie_prior_changes_choice':int(np.argmax(visits))!=prior_tie_winner,
        'root_visited':int(np.count_nonzero(visits)),'root_unvisited_prior_mass':float(prior[visits==0].sum()),
        'same_greedy_as_prior':int(np.argmax(pi))==int(np.argmax(prior)),
        'kl_target_prior':float(np.sum(pi[pi>0]*np.log(pi[pi>0]/prior[pi>0]))),
        'evaluation_depths':depths,'environment_steps':steps,'terminal_simulations':terminal}


def sample_positions(run,iteration,count):
    import numpy as np
    from riftbound_zero.game import Game
    config=json.loads((run/'config.json').read_text(encoding='utf-8'))
    records=[json.loads(x) for x in (run/f'records/iter_{iteration:04d}.jsonl').read_text().splitlines()]
    with np.load(run/f'data/iter_{iteration:04d}.npz',allow_pickle=False) as data:
        sizes=np.diff(data['offsets'])
    choices=sorted((hashlib.sha256(f'audit-v1:{iteration}:{i}'.encode()).digest(),i) for i,n in enumerate(sizes) if n>1)
    selected={i for _,i in choices[:count]};row=0;positions=[];kinds=Counter();all_sizes=[]
    for record in records:
        if record['status']!='completed':continue
        game=Game(record['seed'],config['provenance']['game_config'])
        for index,step in enumerate(record['trace']):
            kinds[game.decision['kind']]+=1;all_sizes.append(len(game.legal()))
            if row in selected:positions.append({'game':game.clone(),'seed':record['seed'],'step':index,'kind':game.decision['kind']})
            if list(game.step(step['action']))!=step['chance']:raise ValueError('Recorded revelation changed')
            row+=1
        if not game.over or game.result()!=record['outcome']:raise ValueError('Recorded result changed')
    if row!=len(sizes):raise ValueError('Position boundaries differ')
    return positions,{'games':len(records),'positions':row,'forced_positions':sum(x==1 for x in all_sizes),
        'nonforced_positions':sum(x>1 for x in all_sizes),'legal_more_than_15':sum(x>15 for x in all_sizes),'kinds':dict(kinds)}


def main():
    import numpy as np
    import torch
    from riftbound_zero.network import load_checkpoint,Evaluator
    from riftbound_zero.search import search
    from scripts.farm_io import atomic_json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-adaptive-010')
    parser.add_argument('--iteration',type=int,default=1092)
    parser.add_argument('--positions',type=int,default=24)
    parser.add_argument('--output',type=Path,default=ROOT/'research/training-review-2026-12-07/search.json')
    args=parser.parse_args();run=args.run.resolve();torch.set_num_threads(1)
    positions,stats=sample_positions(run,args.iteration,args.positions)
    configs=[(358,16,True),(358,64,True),(358,16,False),(358,64,False),(args.iteration,16,False),(args.iteration,64,False)]
    output={'run':str(run),'iteration':args.iteration,'sampling':'24 nonforced positions chosen by seed-independent hash from one complete 16-game shard',
        'recorded_game_stats':stats,'configs':[]}
    for model_iteration,budget,noisy in configs:
        model,_=load_checkpoint(run/f'models/iter_{model_iteration:04d}.pt');evaluator=Evaluator(model);rows=[];started=time.monotonic()
        for i,position in enumerate(positions):
            seed=6_711_003+i
            result=probe(position['game'],evaluator,budget,seed,noisy)
            if i<2:
                control=search(position['game'],evaluator,simulations=budget,seed=seed,selfplay=noisy)
                np.testing.assert_array_equal(result['visits'],control.visits);np.testing.assert_allclose(result['policy'],control.policy,rtol=0,atol=1e-7)
            rows.append({'seed':position['seed'],'step':position['step'],'kind':position['kind'],**result})
        depths=[x for r in rows for x in r['evaluation_depths'][1:]]
        record={'model_iteration':model_iteration,'simulations':budget,'selfplay_noise':noisy,'seconds':time.monotonic()-started,
            'summary':{'positions':len(rows),'mean_root_coverage':float(np.mean([r['root_visited']/r['legal'] for r in rows])),
            'mean_unvisited_prior_mass':float(np.mean([r['root_unvisited_prior_mass'] for r in rows])),
            'greedy_prior_agreement':float(np.mean([r['same_greedy_as_prior'] for r in rows])),
            'top_visit_tie_share':float(np.mean([r['top_visit_tie'] for r in rows])),
            'tie_prior_changes_choice_share':float(np.mean([r['tie_prior_changes_choice'] for r in rows])),
            'mean_leaf_depth':float(np.mean(depths)),'leaf_depth_one_share':float(np.mean(np.asarray(depths)==1)),
            'mean_policy_kl':float(np.mean([r['kl_target_prior'] for r in rows])),'terminal_simulations':sum(r['terminal_simulations'] for r in rows)},'positions':rows}
        output['configs'].append(record);atomic_json(args.output,output)
        print(json.dumps({k:v for k,v in record.items() if k!='positions'}),flush=True)


if __name__=='__main__':main()
