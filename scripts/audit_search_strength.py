"""Small frozen-weight, paired-seat search-budget pilot; does not alter training."""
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
    from riftbound_zero.network import load_checkpoint,Evaluator
    from riftbound_zero.search import search,verify_core_pin
    from scripts.track_elo import below_normal
    below_normal();torch.set_num_threads(1);verify_core_pin()
    model,_=load_checkpoint(job['checkpoint'],provenance=job['provenance']);evaluator=Evaluator(model)
    games=[]
    for seat in (0,1):
        def per_seat(game,evaluator,**kwargs):
            kwargs['simulations']=job['budget'] if game.to_move==seat else 16
            return search(game,evaluator,**kwargs)
        trainer.search=per_seat
        result=trainer.episode(Game,evaluator,seed=job['seed'],simulations=16,max_decisions=1600,
            network_seat=seat,opponent=evaluator,temperature_decisions=0,game_config=job['provenance']['game_config'])
        result.pop('samples',None);result['candidate_seat']=seat
        if result['status']=='completed':
            replay=Game(job['seed'],job['provenance']['game_config'])
            for step in result['trace']:
                if list(replay.step(step['action']))!=step['chance']:raise ValueError('Audit replay revelation differs')
            if not replay.over or replay.result()!=result['outcome']:raise ValueError('Audit replay outcome differs')
        games.append(result)
    return {**job,'games':games}


def main():
    from scripts.evaluate_strength import input_model
    from scripts.farm_io import atomic_json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-adaptive-010')
    parser.add_argument('--pairs',type=int,default=8)
    parser.add_argument('--workers',type=int,default=2)
    parser.add_argument('--output',type=Path,default=ROOT/'research/training-review-2026-12-07/strength.json')
    args=parser.parse_args();info=input_model(args.run/'models/iter_0358.pt')
    jobs=[{'budget':budget,'seed':8_912_734_622_000_000+i,'pair':i,'checkpoint':info['path'],'provenance':info['provenance'],'sha256':info['sha256']} for budget in (1,64) for i in range(args.pairs)]
    result={'scope':'Frozen champion 358 in both seats. Candidate budget 1 (raw greedy prior) or 64 against budget 16. Same seeds and paired seats; pilot only, not a conclusive strength test.','model':info,'records':[]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with ProcessPoolExecutor(args.workers,mp_context=multiprocessing.get_context('spawn')) as pool:
        futures={pool.submit(play,job):job for job in jobs}
        for future in as_completed(futures):
            record=future.result();result['records'].append(record)
            summary={}
            for budget in (1,64):
                completed=[r for r in result['records'] if r['budget']==budget and all(g['status']=='completed' for g in r['games'])]
                scores=[sum(g['outcome'][g['candidate_seat']] for g in r['games'])/2 for r in completed]
                summary[str(budget)]={'complete_pairs':len(scores),'games':2*len(scores),'score':sum(scores)/len(scores) if scores else None}
            result['summary']=summary;atomic_json(args.output,result)
            print(json.dumps({'completed_jobs':len(result['records']),'planned_jobs':len(jobs),'summary':summary}),flush=True)


if __name__=='__main__':
    multiprocessing.freeze_support();main()
