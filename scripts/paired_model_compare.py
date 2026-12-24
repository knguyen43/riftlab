"""Frozen, paired-seat comparison of two experiment arms (not an Elo import)."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import math
import multiprocessing as mp
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def check_fresh_seeds(run,seeds):
    config=json.loads((run/'config.json').read_text())
    summary=json.loads((run/'summary.json').read_text())
    # Training uses seed + iteration*1e6 + game_index; quick checks use9e9.
    # Keep this comparison in an explicitly separate high namespace and also
    # check the actual independent Elo history and any unfinished plans.
    maximum=config['training']['seed']+(summary['latest_iteration']+1)*1_000_000+config['training']['games']
    if min(seeds)<=max(maximum,10_000_000_000):raise ValueError('Comparison seed overlaps a training/quick-check namespace')
    used=set()
    bootstrap=run/'canonical-bootstrap.json'
    if bootstrap.exists():used.update(json.loads(bootstrap.read_text()).get('seeds',[]))
    for path in (run/'elo').glob('*/state.json'):
        state=json.loads(path.read_text());used.update(x['seed'] for x in state['matches'].values())
    for path in (run/'elo').glob('*/batches/*/plan.json'):
        used.update(x['seed'] for x in json.loads(path.read_text()).get('jobs',[]))
    if used & seeds:raise ValueError('Comparison seeds already appear in Elo or bootstrap data')


def summarize(records, planned):
    import numpy as np
    complete=[r for r in records if len(r['games'])==2 and all(g['status']=='completed' for g in r['games'])]
    scores=[sum(g['outcome'][g['network_seat']] for g in r['games'])/2 for r in complete]
    games=[g for r in records for g in r['games']]
    scored=[g['outcome'][g['network_seat']] for r in complete for g in r['games']]
    positive=sum(v>.5 for v in scores);negative=sum(v<.5 for v in scores);n=positive+negative
    p=sum(math.comb(n,k) for k in range(positive,n+1))/2**n if n else 1.
    if scores:
        rng=np.random.default_rng(79311);a=np.asarray(scores)
        boot=a[rng.integers(0,len(a),size=(10000,len(a)))].mean(1)
        ci=np.quantile(boot,[.025,.975]).tolist() if len(set(scores))>1 else None
        radius=math.sqrt(math.log(40)/(2*len(a)))
        bound=[max(0.,float(a.mean())-radius),min(1.,float(a.mean())+radius)]
    else:ci=bound=None
    return {'planned_pairs':planned,'complete_pairs':len(scores),'attempted_games':len(games),'scored_games':len(scored),
            'wins':sum(x>.5 for x in scored),'losses':sum(x<.5 for x in scored),'draws':sum(x==.5 for x in scored),
            'candidate_score':sum(scores)/len(scores) if scores else None,'paired_bootstrap95':ci,
            'bootstrap_note':'No informative bootstrap interval when all observed pairs have the same score; use the conservative bound.',
            'hoeffding95':bound,'positive_pairs':positive,'negative_pairs':negative,'one_sided_sign_p':p,
            'failed_games':sum(g['status']=='failed' for g in games),'capped_games':sum(g['status']=='truncated' for g in games)}


def main():
    from scripts.evaluate_strength import input_model
    from scripts.track_elo import initialize_worker, validated_pair, assert_current_source
    from scripts.elo_ladder import digest, file_sha
    from scripts.search_budget import copy_verified
    from scripts.farm_io import atomic_json
    from scripts.train_headless import run_lock
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate',type=Path,required=True);parser.add_argument('--control',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--pairs',type=int,default=64)
    parser.add_argument('--workers',type=int,default=2);parser.add_argument('--simulations',type=int,default=32)
    parser.add_argument('--seed-start',type=int,default=9_972_649_000_000_000)
    parser.add_argument('--candidate-label',default='latest-learner actor')
    parser.add_argument('--control-label',default='champion actor')
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    if min(args.pairs,args.workers,args.simulations)<1:parser.error('Counts must be positive')
    with run_lock(out):
        if (out/'plan.json').exists():
            plan=json.loads((out/'plan.json').read_text())
            if (plan['pairs'],plan['simulations'],plan['seed_start'])!=(args.pairs,args.simulations,args.seed_start):
                raise ValueError('Resume settings differ from the frozen plan')
            for label,path in [('candidate',args.candidate),('control',args.control)]:
                if file_sha(path)!=plan[label]['sha256']:raise ValueError('Original comparison checkpoint changed')
        else:
            infos={}
            for label,path in [('candidate',args.candidate),('control',args.control)]:
                check_fresh_seeds(path.resolve().parent.parent,set(range(args.seed_start,args.seed_start+args.pairs)))
                dest=out/'frozen'/f'{label}.pt';copy_verified(path.resolve(),dest);infos[label]=input_model(dest)
                assert_current_source(infos[label])
            if infos['candidate']['provenance']!=infos['control']['provenance']:raise ValueError('Different inference/rules protocols')
            plan={**infos,'pairs':args.pairs,'simulations':args.simulations,'seed_start':args.seed_start,
                  'source_sha256':file_sha(__file__),'labels':[args.candidate_label,args.control_label],
                  'purpose':'Direct experiment comparison; equal iteration numbers are distinct arms, never Elo IDs',
                  'max_decisions':1600,'game_config':infos['candidate']['provenance']['game_config']}
            atomic_json(out/'plan.json',plan)
        records=[];jobs=[];(out/'pairs').mkdir(exist_ok=True)
        for i in range(args.pairs):
            job={'candidate':plan['candidate'],'opponent':plan['control'],'label':'control arm','pair':i,
                 'seed':args.seed_start+i,'simulations':args.simulations,'max_decisions':1600,'game_config':plan['game_config']}
            identity=digest(job);path=out/'pairs'/f'{i:04d}.json'
            if path.exists():
                cached=json.loads(path.read_text())
                if cached['identity']!=identity or cached['record_sha256']!=digest(cached['record']):raise ValueError('Comparison cache changed')
                records.append(cached['record'])
            else:jobs.append((job,path,identity))
        def publish(status):
            atomic_json(out/'summary.json',{'status':status,'plan':plan,'results':summarize(records,args.pairs),
                'limits':['Small relative-strength pilot; not a human Elo estimate or champion promotion.',
                          'Complete seed pairs only; exclusions and uncertainty are reported.',
                          'All played games use the unchanged32-simulation protocol; every completed trace is replay validated.']})
        publish('running');ctx=mp.get_context('spawn');stop=ctx.Event()
        try:
            with ProcessPoolExecutor(args.workers,mp_context=ctx,initializer=initialize_worker,initargs=(stop,)) as pool:
                pending={pool.submit(validated_pair,j):(p,key) for j,p,key in jobs}
                try:
                    for future in as_completed(pending):
                        path,identity=pending[future];record=future.result()
                        atomic_json(path,{'identity':identity,'record':record,'record_sha256':digest(record)})
                        records.append(record);publish('running')
                        print(json.dumps({'pairs':len(records),'planned':args.pairs}),flush=True)
                        if (out/'STOP').exists():raise KeyboardInterrupt('Comparison stop requested')
                except BaseException:
                    stop.set()
                    for future in pending:future.cancel()
                    raise
        except BaseException:
            stop.set();publish('interrupted');raise
        for label in ['candidate','control']:
            if file_sha(plan[label]['path'])!=plan[label]['sha256']:raise ValueError('Frozen weights changed')
        publish('complete')


if __name__=='__main__':
    mp.freeze_support();main()
