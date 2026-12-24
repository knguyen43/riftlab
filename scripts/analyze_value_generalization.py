"""Reproduce frozen learner updates; compare exact outcomes on later unseen games."""
import argparse
import copy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    import numpy as np
    import torch
    from riftbound_zero.network import load_checkpoint
    from riftbound_zero.train import read_shard
    from riftlab_accel.runtime import activated,execution_settings
    from riftlab_accel.training import optimize
    from riftlab_stable.training import smoothed_rows
    from riftlab_stable.validation import value_metrics
    from scripts.farm_io import atomic_json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-gpu-008')
    parser.add_argument('--iterations',type=int,nargs='+',default=[846,862])
    parser.add_argument('--output',type=Path,default=ROOT/'research/value-generalization.json')
    args=parser.parse_args();run=args.run.resolve();torch.set_num_threads(1)
    config=json.loads((run/'config.json').read_text(encoding='utf-8'));cfg=config['training'];provenance=config['provenance']
    def groups(iteration):
        rows=read_shard(run/f'data/iter_{iteration:04d}.npz',provenance);cursor=0;result=[]
        for line in (run/f'records/iter_{iteration:04d}.jsonl').read_text(encoding='utf-8').splitlines():
            record=json.loads(line)
            if record['status']!='completed':continue
            length=len(record['trace']);result.append({'rows':rows[cursor:cursor+length]});cursor+=length
        if cursor!=len(rows):raise ValueError('Game boundaries differ')
        return result
    output={'at':datetime.now(timezone.utc).isoformat(),'run':str(run),'source_provenance':provenance,
        'method':'In-memory CPU updates from real parent checkpoint, preserving optimizer and sampling RNG; hard-outcome NLL averaged equally per game. Later shards never enter either update.',
        'interpretation':'Prediction-error experiment only; no playing-strength improvement is established.', 'experiments':[]}
    for iteration in args.iterations:
        parent=run/f'models/iter_{iteration-1:04d}.pt';base,payload=load_checkpoint(parent,provenance=provenance)
        rows=[row for i in range(iteration-cfg['replay_iterations']+1,iteration+1)
            for row in read_shard(run/f'data/iter_{i:04d}.npz',provenance)]
        checks={str(i):groups(i) for i in (iteration,iteration+1,iteration+2)}
        experiment={'iteration':iteration,'parent_sha256':hashlib.sha256(parent.read_bytes()).hexdigest(),'results':{}}
        for epsilon in (0.,.1):
            model=copy.deepcopy(base);optimizer=torch.optim.AdamW(model.parameters(),lr=cfg['learning_rate'],weight_decay=1e-4)
            optimizer.load_state_dict(copy.deepcopy(payload['optimizer']))
            rng=np.random.default_rng();rng.bit_generator.state=copy.deepcopy(payload['rng_state']['numpy'])
            with activated(execution_settings('cpu')):
                optimize(model,optimizer,smoothed_rows(rows,epsilon),steps=cfg['train_steps'],batch_size=cfg['batch_size'],rng=rng)
            metrics={i:value_metrics(model,g) for i,g in checks.items()}
            experiment['results'][str(epsilon)]=metrics
            print(json.dumps({'iteration':iteration,'smoothing':epsilon,'metrics':metrics}),flush=True)
        output['experiments'].append(experiment)
        atomic_json(args.output,output)
    print(f'Saved {args.output}',flush=True)


if __name__=='__main__':main()
