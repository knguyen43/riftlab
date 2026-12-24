"""Game-weighted policy/value error and immutable, hash-checked reserved games."""
import hashlib
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from riftbound_zero.train import read_shard,write_shard
from riftlab_stable.validation import holdout_seeds
from scripts.farm_io import atomic_json


def metrics(model,groups):
    if not groups:raise ValueError('No validation games')
    values=[];positions=0;model.eval()
    with torch.no_grad():
        for group in groups:
            if not group['rows']:raise ValueError('Empty validation game')
            nlls=[];ces=[];briers=[]
            for start in range(0,len(group['rows']),256):
                rows=group['rows'][start:start+256];positions+=len(rows)
                x=torch.from_numpy(np.stack([r['x'] for r in rows]))
                logits,v,_=model(x,torch.full((len(rows),),2,dtype=torch.long))
                target=torch.from_numpy(np.stack([r['value'] for r in rows]))
                nlls.extend((-(target*F.log_softmax(v,1)).sum(1)).tolist())
                briers.extend((torch.softmax(v,1)[:,0]-target[:,0]).square().tolist())
                policy=torch.zeros_like(logits);legal=torch.zeros_like(logits,dtype=torch.bool)
                for i,row in enumerate(rows):
                    policy[i,list(row['legal'])]=torch.from_numpy(row['policy'])
                    legal[i,list(row['legal'])]=True
                ces.extend((-(policy*F.log_softmax(logits.masked_fill(~legal,-1e9),1)).sum(1)).tolist())
            values.append([np.mean(nlls),np.mean(ces),np.mean(briers)])
    result=np.asarray(values)
    if not np.isfinite(result).all():raise ValueError('Non-finite validation metrics')
    means=result.mean(0)
    return {'games':len(groups),'positions':positions,'nll':float(means[0]),'policy_ce':float(means[1]),
        'brier':float(means[2]),'joint':float(means[0]+means[1])}


def file_hash(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_bank(run,provenance,origin):
    run=Path(run);root=run/'validation';path=root/'bank.json'
    if not path.exists():return [],[]
    manifest=json.loads(path.read_text(encoding='utf-8'))
    if manifest['provenance']!=provenance or manifest['origin']!=origin:raise ValueError('Validation bank protocol/origin changed')
    result=[];seen=set()
    for item in manifest['games']:
        expected=f"game_{item['iteration']:04d}_{item['seed']}.npz"
        if item['file']!=expected or item['seed'] in seen:raise ValueError('Invalid/duplicate bank game')
        seen.add(item['seed']);data=root/expected
        if file_hash(data)!=item['sha256']:raise ValueError('Validation bank data changed')
        record=root/item['record']
        if record.name!=f"game_{item['iteration']:04d}_{item['seed']}.json" or record.parent!=root:
            raise ValueError('Invalid validation bank record path')
        if file_hash(record)!=item['record_sha256']:raise ValueError('Validation bank trace changed')
        rows=read_shard(data,provenance)
        if len(rows)!=item['positions']:raise ValueError('Bank game length differs')
        result.append({'seed':item['seed'],'iteration':item['iteration'],'rows':rows})
    return result,manifest['games']


def update_bank(run,groups,provenance,origin,cfg,base,capacity):
    run=Path(run);root=run/'validation';root.mkdir(exist_ok=True)
    existing,items=load_bank(run,provenance,origin);known={g['seed'] for g in existing}
    for group in existing:
        if group['iteration']<=origin or group['seed'] not in holdout_seeds(cfg['seed'],group['iteration'],cfg['games'],base.holdout_games):
            raise ValueError('Existing bank contains a training or inherited-seen game')
    for group in groups:
        if group['seed'] in known:continue
        i,seed=group['iteration'],group['seed']
        if i<=origin or seed not in holdout_seeds(cfg['seed'],i,cfg['games'],base.holdout_games):
            raise ValueError('Bank input is not an originally reserved game')
        record=next(r for r in (json.loads(line) for line in (run/f'records/iter_{i:04d}.jsonl').read_text(encoding='utf-8').splitlines()) if r['seed']==seed)
        if record['status']!='completed' or len(record['trace'])!=len(group['rows']):raise ValueError('Bank trace/game mismatch')
        name=f'game_{i:04d}_{seed}';write_shard(root/(name+'.npz'),group['rows'],provenance)
        atomic_json(root/(name+'.json'),record)
        item={'seed':seed,'iteration':i,'file':name+'.npz','sha256':file_hash(root/(name+'.npz')),
            'record':name+'.json','record_sha256':file_hash(root/(name+'.json')),'positions':len(group['rows'])}
        items.append(item);existing.append(group);known.add(seed)
    ordered=sorted(zip(items,existing),key=lambda pair:(pair[0]['iteration'],pair[0]['seed']))[-capacity:]
    items=[x[0] for x in ordered];existing=[x[1] for x in ordered]
    atomic_json(root/'bank.json',{'version':1,'origin':origin,'provenance':provenance,'games':items})
    return existing
