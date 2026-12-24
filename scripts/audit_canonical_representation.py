"""Release QA: relabel frozen real game states and compare value/action scores."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))


def main():
    import numpy as np
    import torch
    from test_canonical import relabel
    from riftbound_zero.game import Game
    from riftlab_canonical.encoding import encode
    from riftlab_canonical.network import load_checkpoint,CanonicalNet,Evaluator
    from scripts.farm_io import atomic_json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=ROOT/'runs/irelia-adaptive-010')
    parser.add_argument('--iteration',type=int,default=1092)
    parser.add_argument('--positions',type=int,default=120)
    parser.add_argument('--output',type=Path,default=ROOT/'research/canonical-invariance.json')
    args=parser.parse_args();torch.set_num_threads(1)
    core,_=load_checkpoint(args.source/'models/iter_0358.pt');evaluate=Evaluator(CanonicalNet(core))
    config=json.loads((args.source/'config.json').read_text(encoding='utf-8'))
    records=[json.loads(line) for line in (args.source/f'records/iter_{args.iteration:04d}.jsonl').read_text().splitlines()]
    indices=sorted((hashlib.sha256(f'canonical-audit:{r["seed"]}:{i}'.encode()).digest(),r['seed'],i)
        for r in records for i in range(len(r['trace'])))[:args.positions]
    selected={(seed,i) for _,seed,i in indices};kinds={};cases=0;max_value=max_policy=0.
    for record in records:
        g=Game(record['seed'],config['provenance']['game_config'])
        for index,step in enumerate(record['trace']):
            if (record['seed'],index) in selected:
                for permutation in (index+1100,index+2200):
                    other,actions=relabel(g,permutation)
                    for viewer in (0,1):
                        x,y=encode(g,viewer),encode(other,viewer)
                        np.testing.assert_array_equal(x[:8192],y[:8192],err_msg=g.decision['kind'])
                        legal=g.legal() if viewer==g.to_move else []
                        renamed=other.legal() if viewer==other.to_move else []
                        p,v,_=evaluate(x,legal);q,w,_=evaluate(y,renamed)
                        max_value=max(max_value,float(np.max(np.abs(v-w))))
                        for i,a in enumerate(legal):max_policy=max(max_policy,abs(float(p[i])-float(q[renamed.index(actions[a])])))
                        cases+=1
                kinds[g.decision['kind']]=kinds.get(g.decision['kind'],0)+1
            if list(g.step(step['action']))!=step['chance']:raise ValueError('Source trace changed')
        if not g.over or g.result()!=record['outcome']:raise ValueError('Source outcome changed')
    if max_value>1e-7 or max_policy>1e-7:raise ValueError('Canonical model is not relabeling-consistent')
    report={'status':'passed','source_iteration':args.iteration,'positions':len(selected),'permutations_per_position':2,
        'viewers_per_permutation':2,'prediction_comparisons':cases,'max_value_difference':max_value,
        'max_corresponding_action_probability_difference':max_policy,'decision_kinds':kinds,
        'method':'Rename all physical main/champion card IDs, shuffle object insertion order, update references; preserve semantic hands/decks/choices. Compare canonical state, values and corresponding legal-action probabilities.'}
    atomic_json(args.output,report);print(json.dumps(report))


if __name__=='__main__':main()
