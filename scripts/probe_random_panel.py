"""Freeze weights to separate evaluation-panel and search-protocol changes."""
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    import torch
    from scripts.checkpoint_io import load_checkpoint,Evaluator
    from scripts.track_elo import below_normal
    from riftlab_fastplay.runtime import activated
    from riftlab_canonical.game import Game
    import riftbound_zero.train as train
    below_normal()
    torch.set_num_threads(1)
    source=ROOT/'runs/irelia-fastplay-013'
    model478,p=load_checkpoint(source/'models/iter_0478.pt')
    model490,_=load_checkpoint(source/'models/iter_0490.pt')
    old,new=Evaluator(model478),Evaluator(model490)
    def hybrid(policy,value):
        def query(*args):
            priors,_,margin=policy(*args)
            _,values,_=value(*args)
            return priors,values,margin
        return query
    out={'scope':'Frozen weights; reused evaluation seeds; diagnostic counterfactuals only, not a fresh strength estimate.',
        'conditions':{},'limitations':['Hybrid evaluators combine outputs of two complete networks, not incompatible hidden representations.',
            'A changed outcome on one seed is a trajectory-specific effect, not an estimate of overall playing strength.']}
    path=ROOT/'research/random-panel-cause-probe.json'
    conditions=[('478_fastplay',old,4),('policy478_value490',hybrid(old,new),1),('policy490_value478',hybrid(new,old),1)]
    with activated(p['provenance']['acceleration']['execution'],p['provenance']['stability']['settings'],p['provenance']['adaptive']['settings']):
        for name,evaluator,pairs in conditions:
            records=[]
            for pair in range(pairs):
                for seat in (0,1):
                    result=train.episode(Game,evaluator,seed=9_000_001_203+pair,simulations=16,max_decisions=1600,
                        temperature_decisions=0,network_seat=seat,game_config=p['provenance']['game_config'])
                    assert result['status']=='completed',result.get('error')
                    result.pop('samples',None)
                    result['network_seat']=seat
                    records.append(result)
                print(json.dumps({'condition':name,'pair':pair,'outcomes':[g['outcome'][g['network_seat']] for g in records[-2:]]}),flush=True)
            out['conditions'][name]={'wins':sum(g['outcome'][g['network_seat']]>.5 for g in records),'games':len(records),'records':records}
            path.write_text(json.dumps(out,indent=2)+'\n')
    out['status']='complete'
    path.write_text(json.dumps(out,indent=2)+'\n')


if __name__=='__main__':main()
