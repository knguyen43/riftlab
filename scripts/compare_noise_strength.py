"""Bounded fresh-seed strength check alongside an unchanged training run."""
import argparse
from concurrent.futures import ProcessPoolExecutor,as_completed
from datetime import datetime,timezone
import json
import multiprocessing as mp
from pathlib import Path
import secrets
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    import numpy as np
    import torch
    from scripts.evaluate_strength import input_model,play_compatible_pair,summarize,sha
    from scripts.track_elo import initialize_worker,below_normal
    from scripts.farm_io import atomic_json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-noise-016')
    parser.add_argument('--iteration',type=int,required=True)
    parser.add_argument('--opponents',type=int,nargs='+',default=[751,359])
    parser.add_argument('--pairs',type=int,default=16)
    parser.add_argument('--workers',type=int,default=2)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();below_normal();torch.set_num_threads(1)
    if min(args.pairs,args.workers)<1:parser.error('Positive pair and worker counts required')
    run=args.run.resolve();candidate=input_model(run/f'models/iter_{args.iteration:04d}.pt')
    opponents={f'Checkpoint {i}':input_model(run/f'models/iter_{i:04d}.pt') for i in args.opponents}
    if any(i==args.iteration for i in args.opponents) or len(opponents)!=len(args.opponents):parser.error('Distinct other opponents required')
    assert all(i['provenance']==candidate['provenance'] for i in opponents.values())
    folder=args.output.resolve();folder.mkdir(parents=True,exist_ok=False);(folder/'pairs').mkdir()
    seed=10_000_000_000_000_000+secrets.randbits(50)
    plan={'run':run.name,'candidate':candidate,'opponents':opponents,'pairs_per_opponent':args.pairs,
        'simulations':16,'workers':args.workers,'seed_start':seed,'max_decisions':1600,
        'game_config':candidate['provenance']['game_config'],'evaluation_source_sha256':sha(ROOT/'scripts/evaluate_strength.py'),
        'scope':'Frozen candidate, fresh independent seed pairs, two seats each; no training changes; no random opponents.',
        'created':datetime.now(timezone.utc).isoformat()}
    atomic_json(folder/'plan.json',plan);records=[]
    def save(status):
        result={'status':status,'plan':plan,'pairs_completed':len(records),
            'results':summarize(records,args.pairs,len(opponents)),'paired_seed_bootstrap95':{}}
        for label in opponents:
            scores=np.asarray([sum(g['outcome'][g['network_seat']] for g in r['games'])/2 for r in records
                if r['opponent']==label and all(g['status']=='completed' for g in r['games'])])
            if len(scores):
                rng=np.random.default_rng(20261209)
                means=scores[rng.integers(0,len(scores),size=(20000,len(scores)))].mean(1)
                result['paired_seed_bootstrap95'][label]=np.percentile(means,[2.5,97.5]).tolist()
        atomic_json(folder/'summary.json',result)
        return result
    context=mp.get_context('spawn');stop=context.Event()
    print(json.dumps({'candidate':args.iteration,'opponents':args.opponents,'planned_games':2*args.pairs*len(opponents),'workers':args.workers}),flush=True)
    save('running')
    try:
        with ProcessPoolExecutor(args.workers,mp_context=context,initializer=initialize_worker,initargs=(stop,)) as pool:
            pending={}
            for index,(label,opponent) in enumerate(opponents.items()):
                for pair in range(args.pairs):
                    job={'candidate':candidate,'opponent':opponent,'label':label,'pair':pair,'seed':seed+pair,
                        'simulations':16,'max_decisions':1600,'game_config':plan['game_config']}
                    pending[pool.submit(play_compatible_pair,job)]=folder/'pairs'/f'opponent{index}-pair{pair:03d}.json'
            for future in as_completed(pending):
                record=future.result();atomic_json(pending[future],record);records.append(record);save('running')
                if len(records)%8==0:print(json.dumps({'completed_pairs':len(records),'planned_pairs':args.pairs*len(opponents)}),flush=True)
    except BaseException:
        stop.set();save('interrupted');raise
    for info in [candidate,*opponents.values()]:assert sha(info['path'])==info['sha256']
    result=save('complete');print(json.dumps({'status':'complete','results':result['results'],'paired_seed_bootstrap95':result['paired_seed_bootstrap95']}),flush=True)


if __name__=='__main__':
    mp.freeze_support();main()
