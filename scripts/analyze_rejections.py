"""Frozen update-size ablation; future games are audit-only, never selection data."""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def groups(run,iteration,provenance,holdout_only=True):
    from riftbound_zero.train import read_shard
    from riftlab_stable.validation import holdout_seeds
    rows=read_shard(run/f'data/iter_{iteration:04d}.npz',provenance)
    selected=holdout_seeds(230,iteration,16,3);cursor=0;result=[]
    for line in (run/f'records/iter_{iteration:04d}.jsonl').read_text(encoding='utf-8').splitlines():
        record=json.loads(line)
        if record['status']!='completed':continue
        size=len(record['trace']);entry={'seed':record['seed'],'iteration':iteration,'rows':rows[cursor:cursor+size]};cursor+=size
        if not holdout_only or entry['seed'] in selected:result.append(entry)
    if cursor!=len(rows):raise ValueError('Row boundaries differ')
    return result


def metrics(model,groups):
    import numpy as np
    import torch
    import torch.nn.functional as F
    values=[];model.eval()
    with torch.no_grad():
        for group in groups:
            losses=[];policies=[]
            for start in range(0,len(group['rows']),256):
                rows=group['rows'][start:start+256]
                x=torch.from_numpy(np.stack([r['x'] for r in rows]))
                logits,v,_=model(x,torch.full((len(rows),),2,dtype=torch.long))
                z=torch.from_numpy(np.stack([r['value'] for r in rows]))
                losses.extend((-(z*F.log_softmax(v,1)).sum(1)).tolist())
                for row,policy in zip(rows,logits):
                    target=torch.from_numpy(row['policy'])
                    policies.append(float(-(target*F.log_softmax(policy[list(row['legal'])],0)).sum()))
            values.append([float(np.mean(losses)),float(np.mean(policies))])
    a=np.asarray(values)
    return {'games':len(groups),'nll':float(a[:,0].mean()),'policy_ce':float(a[:,1].mean()),
        'joint':float(a.mean(0).sum()),'per_game_nll':a[:,0].tolist()}


def main():
    import numpy as np
    import torch
    from riftbound_zero.network import load_checkpoint
    from riftbound_zero.train import read_shard
    from riftlab_stable.training import smoothed_rows
    from riftlab_stable.validation import split_replay,flatten
    from riftlab_accel.runtime import activated,execution_settings
    from riftlab_accel.training import optimize
    from scripts.farm_io import atomic_json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-stable-009')
    parser.add_argument('--iterations',type=int,nargs='+',default=[886,898,910,922,934,946,958,970])
    parser.add_argument('--output',type=Path,default=ROOT/'research/rejection-ablation.json')
    args=parser.parse_args();run=args.run.resolve();torch.set_num_threads(1)
    config=json.loads((run/'config.json').read_text());p=config['provenance'];cfg=config['training']
    output={'run':str(run),'method':'Frozen parent weights/optimizer/RNG. Three-shard training, original game split. Bank = 48 reserved whole games through current iteration; future audit = 9 reserved games from next three iterations, never used for selection.','experiments':[]}
    for iteration in args.iterations:
        model,parent=load_checkpoint(run/f'models/iter_{iteration-1:04d}.pt',provenance=p)
        replay=[row for i in range(iteration-2,iteration+1) for row in read_shard(run/f'data/iter_{i:04d}.npz',p)]
        train,heldout=split_replay({'run':run,'iteration':iteration,'training':cfg,'source_iteration':872},replay,3)
        train=smoothed_rows(flatten(train),.1)
        bank=[g for i in range(iteration-15,iteration+1) if i>872 for g in groups(run,i,p)]
        future=[g for i in range(iteration+1,iteration+4) for g in groups(run,i,p)]
        before={'holdout':metrics(model,heldout),'bank':metrics(model,bank),'future':metrics(model,future)}
        entry={'iteration':iteration,'before':before,'candidates':[]}
        for lr in (.001,.0003,.0001):
            candidate=copy.deepcopy(model);optimizer=torch.optim.AdamW(candidate.parameters(),lr=lr,weight_decay=1e-4)
            optimizer.load_state_dict(copy.deepcopy(parent['optimizer']))
            for group in optimizer.param_groups:group['lr']=lr
            rng=np.random.default_rng();rng.bit_generator.state=copy.deepcopy(parent['rng_state']['numpy']);done=0
            with activated(execution_settings('cpu')):
                for steps in (8,16,32,64,128):
                    optimize(candidate,optimizer,train,steps=steps-done,batch_size=64,rng=rng);done=steps
                    item={'lr':lr,'steps':steps,'holdout':metrics(candidate,heldout),'bank':metrics(candidate,bank),'future':metrics(candidate,future)}
                    entry['candidates'].append(item)
        # Select with bank data alone; audit future games only after selection.
        usable=[x for x in entry['candidates'] if x['lr']==.0001 and x['steps']<=64
            and x['bank']['nll']<=before['bank']['nll']+.02 and x['bank']['policy_ce']<=before['bank']['policy_ce']+.01]
        selected=min(usable,key=lambda x:(x['bank']['joint'],x['steps'])) if usable else None
        control=next(x for x in entry['candidates'] if x['lr']==.001 and x['steps']==128)
        entry['selected']=selected
        output['experiments'].append(entry);atomic_json(args.output,output)
        print(json.dumps({'iteration':iteration,'control_rejected':control['holdout']['nll']>before['holdout']['nll']+.02,
            'control_delta':{k:control[k]['nll']-before[k]['nll'] for k in ('holdout','bank','future')},
            'selected_steps':selected['steps'] if selected else 0,
            'selected_delta':{k:selected[k]['nll']-before[k]['nll'] for k in ('holdout','bank','future')} if selected else {}}),flush=True)


if __name__=='__main__':main()

