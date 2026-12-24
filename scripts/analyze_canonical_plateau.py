"""Read-only CPU ablation of frozen canonical training updates.

Writes research evidence only. Production weights, optimizer, settings and
validation bank are never opened for writing. Future reserved games are
reported after selection and never used to choose a candidate.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def groups_for(run,iteration,config):
    from riftlab_canonical.data import read_shard
    from riftlab_stable.validation import holdout_seeds
    rows=read_shard(run/f'data/iter_{iteration:04d}.npz',config['provenance'])
    held=holdout_seeds(config['training']['seed'],iteration,config['training']['games'],3)
    cursor=0;train=[];reserved=[]
    for line in (run/f'records/iter_{iteration:04d}.jsonl').read_text(encoding='utf-8').splitlines():
        r=json.loads(line)
        if r['status']!='completed':continue
        n=len(r['trace']);group={'seed':r['seed'],'iteration':iteration,'rows':rows[cursor:cursor+n]};cursor+=n
        (reserved if r['seed'] in held else train).append(group)
    if cursor!=len(rows) or len(reserved)!=3:raise ValueError('Invalid recorded split')
    return train,reserved


def measure(model,groups):
    import numpy as np
    import torch
    import torch.nn.functional as F
    per_game=[];model.eval()
    with torch.no_grad():
        for group in groups:
            total=np.zeros(3);count=0
            for start in range(0,len(group['rows']),256):
                rows=group['rows'][start:start+256];n=len(rows)
                x=torch.from_numpy(np.stack([r['x'] for r in rows]));z=torch.from_numpy(np.stack([r['value'] for r in rows]))
                logits,v,_=model(x,torch.full((n,),2,dtype=torch.long));lp=F.log_softmax(v,1)
                hard=-(z*lp).sum(1);smooth=-((z*.9+.05)*lp).sum(1)
                target=torch.zeros_like(logits);mask=torch.zeros_like(logits,dtype=torch.bool)
                for j,row in enumerate(rows):
                    target[j,list(row['legal'])]=torch.from_numpy(row['policy']);mask[j,list(row['legal'])]=True
                ce=-(target*F.log_softmax(logits.masked_fill(~mask,-1e9),1)).sum(1)
                total+=np.asarray([hard.double().sum().item(),smooth.double().sum().item(),ce.double().sum().item()]);count+=n
            per_game.append((total/count).tolist())
    means=np.mean(per_game,axis=0)
    return {'games':len(groups),'positions':sum(len(g['rows']) for g in groups),
        **dict(zip(('hard_nll','smoothed_nll','policy_ce'),means.tolist())),
        'hard_joint':float(means[0]+means[2]),'smoothed_joint':float(means[1]+means[2]),'per_game':per_game}


def select(before,candidates,criterion):
    eligible=[c for c in candidates if c['bank']['hard_nll']<=before['hard_nll']+.02 and c['bank']['policy_ce']<=before['policy_ce']+.01]
    if criterion=='policy':key='policy_ce'
    elif criterion=='smoothed':key='smoothed_joint'
    else:key='hard_joint'
    eligible=[c for c in eligible if c['bank'][key]<before[key]-1e-6]
    return min(eligible,key=lambda c:(c['bank'][key],c['steps'])) if eligible else None


def main():
    import numpy as np
    import torch
    from scripts.checkpoint_io import load_checkpoint
    from scripts.farm_io import atomic_json
    from scripts.track_elo import below_normal
    from riftlab_stable.training import smoothed_rows
    from riftlab_stable.validation import flatten
    from riftlab_accel.runtime import activated,execution_settings
    from riftlab_accel.training import optimize
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-canonical-011')
    parser.add_argument('--iterations',type=int,nargs='+',default=[450,470])
    parser.add_argument('--arms',nargs='+',choices=['stored_adam_smoothed','fresh_adam_smoothed','stored_adam_hard_value'],default=['stored_adam_smoothed','fresh_adam_smoothed','stored_adam_hard_value'])
    parser.add_argument('--output',type=Path,default=ROOT/'research/plateau-review-2026-12-08/frozen-ablation.json')
    args=parser.parse_args();below_normal();torch.set_num_threads(1)
    run=args.run.resolve();config=json.loads((run/'config.json').read_text(encoding='utf-8'))
    snapshot=ROOT/'research/plateau-review-2026-12-08/summary-through474.json'
    summary=json.loads(snapshot.read_text(encoding='utf-8'));index={m['iteration']:m for m in summary['metrics']}
    out={'scope':'Read-only CPU frozen-update audit; no production mutations. One torch thread, below-normal priority.',
        'snapshot_sha256':hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        'method':'Same parent weights, stored optimizer and NumPy minibatch RNG. Reconstruct current48 reserved games; next9 are audit-only. CPU arithmetic can differ from production DirectML. Arms: unchanged Adam, fresh Adam, hard-value labels. Prefixes1/2/4/8/16/32/64. Policy/smoothed counterfactual selects with current bank alone; no strength claim.',
        'experiments':[]}
    for iteration in args.iterations:
        train=[];bank=[];future=[]
        for i in range(iteration-15,iteration+4):
            t,h=groups_for(run,i,config)
            if iteration-2<=i<=iteration:train.extend(t)
            if i<=iteration:bank.extend(h)
            else:future.extend(h)
        assert len(bank)==48 and len(future)==9 and len(train)==39
        assert not ({g['seed'] for g in train}&{g['seed'] for g in bank+future})
        model,parent=load_checkpoint(run/f'models/iter_{iteration-1:04d}.pt',provenance=config['provenance'])
        before={'bank':measure(model,bank),'future':measure(model,future)}
        original=index[iteration]['training']['validation']['before']
        assert abs(before['bank']['hard_nll']-original['nll'])<2e-6
        assert abs(before['bank']['policy_ce']-original['policy_ce'])<2e-6
        exp={'iteration':iteration,'parent_checkpoint_sha256':hashlib.sha256((run/f'models/iter_{iteration-1:04d}.pt').read_bytes()).hexdigest(),
            'train_games':39,'train_positions':sum(len(g['rows']) for g in train),'before':before,'arms':[]}
        out['experiments'].append(exp)
        for name,fresh,epsilon in [('stored_adam_smoothed',False,.1),('fresh_adam_smoothed',True,.1),('stored_adam_hard_value',False,0.)]:
            if name not in args.arms:continue
            candidate=copy.deepcopy(model);optimizer=torch.optim.AdamW(candidate.parameters(),lr=.0001,weight_decay=1e-4)
            if not fresh:optimizer.load_state_dict(copy.deepcopy(parent['optimizer']))
            rng=np.random.default_rng();rng.bit_generator.state=copy.deepcopy(parent['rng_state']['numpy'])
            rows=smoothed_rows(flatten(train),epsilon);arm={'name':name,'candidates':[]};done=0
            with activated(execution_settings('cpu')):
                for step in (1,2,4,8,16,32,64):
                    optimize(candidate,optimizer,rows,steps=step-done,batch_size=64,rng=rng);done=step
                    arm['candidates'].append({'steps':step,'bank':measure(candidate,bank),'future':measure(candidate,future)})
            arm['selection']={}
            for criterion in ('hard','smoothed','policy'):
                selected=select(before['bank'],arm['candidates'],criterion)
                arm['selection'][criterion]={'steps':selected['steps'] if selected else 0,
                    'bank_delta':{k:selected['bank'][k]-before['bank'][k] if selected else 0. for k in ('hard_nll','smoothed_nll','policy_ce')},
                    'future_delta':{k:selected['future'][k]-before['future'][k] if selected else 0. for k in ('hard_nll','smoothed_nll','policy_ce')}}
            exp['arms'].append(arm);atomic_json(args.output,out)
            print(json.dumps({'iteration':iteration,'arm':name,'selection':arm['selection']}),flush=True)
    out['status']='complete';atomic_json(args.output,out)


if __name__=='__main__':main()
