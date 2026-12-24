"""Frozen canonicalized 358 against historical 358; separate from either Elo pool."""
import argparse
from concurrent.futures import ProcessPoolExecutor,as_completed
import json
import multiprocessing
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def play(job):
    import torch
    import riftbound_zero.train as trainer
    from riftbound_zero.game import Game
    from scripts.checkpoint_io import load_checkpoint,Evaluator,search
    from scripts.track_elo import below_normal
    below_normal();torch.set_num_threads(1)
    new,_=load_checkpoint(job['candidate']['path'],provenance=job['candidate']['provenance'])
    old,_=load_checkpoint(job['original']['path'],provenance=job['original']['provenance'])
    for key,value in old.state_dict().items():
        if not torch.equal(value,new.core.state_dict()[key]):raise ValueError('Transfer changed a core parameter')
    candidate,original=Evaluator(new),Evaluator(old);trainer.search=search;records=[]
    for seat in (0,1):
        result=trainer.episode(Game,candidate,seed=job['seed'],simulations=16,max_decisions=1600,
            network_seat=seat,opponent=original,temperature_decisions=0,game_config=job['candidate']['provenance']['game_config'])
        result.pop('samples',None);result['candidate_seat']=seat
        if result['status']=='completed':
            replay=Game(job['seed'],job['candidate']['provenance']['game_config'])
            for step in result['trace']:
                if list(replay.step(step['action']))!=step['chance']:raise ValueError('Transfer match replay differs')
            if not replay.over or replay.result()!=result['outcome']:raise ValueError('Transfer result differs')
        records.append(result)
    return {'seed':job['seed'],'games':records}


def main():
    from scripts.evaluate_strength import input_model
    from scripts.farm_io import atomic_json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-canonical-011')
    parser.add_argument('--source',type=Path,default=ROOT/'runs/irelia-adaptive-010')
    parser.add_argument('--pairs',type=int,default=8)
    parser.add_argument('--workers',type=int,default=2)
    parser.add_argument('--output',type=Path,default=ROOT/'research/canonical-transfer-strength.json')
    args=parser.parse_args();candidate=input_model(args.run/'models/iter_0358.pt');original=input_model(args.source/'models/iter_0358.pt')
    result={'scope':'Frozen parameter-identical networks. Canonical observation/action map and corrected ties versus historical representation/ties. Paired seats; same fresh seed; pilot only.','candidate':candidate,'original':original,'pairs':[]}
    jobs=[{'candidate':candidate,'original':original,'seed':8_730_451_000_000_000+i} for i in range(args.pairs)]
    with ProcessPoolExecutor(args.workers,mp_context=multiprocessing.get_context('spawn')) as pool:
        for future in as_completed([pool.submit(play,job) for job in jobs]):
            result['pairs'].append(future.result())
            complete=[p for p in result['pairs'] if all(g['status']=='completed' for g in p['games'])]
            scores=[sum(g['outcome'][g['candidate_seat']] for g in p['games'])/2 for p in complete]
            result['summary']={'planned_pairs':args.pairs,'attempted_pairs':len(result['pairs']),'completed_pairs':len(complete),
                'excluded_pairs':len(result['pairs'])-len(complete),'games':2*len(complete),'score':sum(scores)/len(scores) if scores else None}
            atomic_json(args.output,result);print(json.dumps(result['summary']),flush=True)


if __name__=='__main__':
    multiprocessing.freeze_support();main()
