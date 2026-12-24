"""CPU-only fixed-checkpoint fit audit, including genuinely later games."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def annotate(group,record,config):
    from riftlab_canonical.game import Game
    from riftlab_fastplay.choices import action_groups
    g=Game(record['seed'],config['provenance']['game_config'])
    if record['status']!='completed' or len(group['rows'])!=len(record['trace']):raise ValueError('Unfinished audit trajectory')
    for index,(row,step) in enumerate(zip(group['rows'],record['trace'])):
        row['fit_branch']=len(action_groups(g))>1
        row['fit_kind']=g.decision['kind'];row['fit_progress']=index/len(record['trace'])
        if list(g.step(step['action']))!=step['chance']:raise ValueError('Fit audit replay differs')
    if not g.over or g.result()!=record['outcome']:raise ValueError('Fit audit outcome differs')
    group['actor_hash']=record['farm']['model_sha256']
    return group


def shard_groups(run,iteration,config):
    from riftlab_canonical.data import read_shard
    rows=read_shard(run/f'data/iter_{iteration:04d}.npz',config['provenance']);groups=[];cursor=0
    for line in (run/f'records/iter_{iteration:04d}.jsonl').read_text(encoding='utf-8').splitlines():
        r=json.loads(line)
        if r['status']!='completed':continue
        n=len(r['trace']);group={'seed':r['seed'],'iteration':iteration,'rows':rows[cursor:cursor+n]};cursor+=n
        groups.append(annotate(group,r,config))
    if cursor!=len(rows):raise ValueError('Unassigned audit rows')
    return groups


def measure(model,groups):
    import numpy as np
    import torch
    import torch.nn.functional as F
    records=[];model.eval()
    with torch.no_grad():
        for group in groups:
            rows=group['rows'];parts=[]
            for start in range(0,len(rows),256):
                chunk=rows[start:start+256];n=len(chunk)
                x=torch.from_numpy(np.stack([r['x'] for r in chunk]));z=torch.from_numpy(np.stack([r['value'] for r in chunk]))
                logits,v,_=model(x,torch.full((n,),2,dtype=torch.long));lp=F.log_softmax(v,1);p=torch.softmax(v,1)[:,0]
                target=torch.zeros_like(logits);mask=torch.zeros_like(logits,dtype=torch.bool)
                for j,row in enumerate(chunk):
                    target[j,list(row['legal'])]=torch.from_numpy(row['policy']);mask[j,list(row['legal'])]=True
                ce=-(target*F.log_softmax(logits.masked_fill(~mask,-1e9),1)).sum(1)
                entropy=-(target*target.clamp(min=1e-30).log()).sum(1)
                values=torch.stack((-(z*lp).sum(1),-((z*.9+.05)*lp).sum(1),(p-z[:,0]).square(),
                    ((p>=.5)==(z[:,0]>=.5)).float(),torch.maximum(p,1-p),ce,entropy,(ce-entropy).clamp(min=0)),1)
                parts.append(values.double().numpy())
            a=np.concatenate(parts);branch=np.array([r['fit_branch'] for r in rows]);progress=np.array([r['fit_progress'] for r in rows])
            names=('hard_nll','smoothed_nll','brier','value_accuracy','confidence','policy_ce','target_entropy','policy_kl')
            means=dict(zip(names,a.mean(0).tolist()))
            for name,col in (('branch_policy_ce',5),('branch_target_entropy',6),('branch_policy_kl',7)):
                means[name]=float(a[branch,col].mean()) if branch.any() else None
            phases={}
            for label,keep in (('early',progress<.25),('middle',(progress>=.25)&(progress<.75)),('late',progress>=.75)):
                phases[label]={'hard_nll':float(a[keep,0].mean()),'confidence':float(a[keep,4].mean())}
            records.append({'seed':group['seed'],'positions':len(rows),'branch_positions':int(branch.sum()),'metrics':means,'phases':phases})
    game={};position={}
    for key in records[0]['metrics']:
        valid=[r for r in records if r['metrics'][key] is not None]
        game[key]=float(np.mean([r['metrics'][key] for r in valid]))
        w=np.array([r['branch_positions'] if key.startswith('branch_') else r['positions'] for r in valid])
        position[key]=float(np.average([r['metrics'][key] for r in valid],weights=w))
    phases={key:{m:float(np.mean([r['phases'][key][m] for r in records])) for m in ('hard_nll','confidence')} for key in ('early','middle','late')}
    return {'games':len(records),'positions':sum(r['positions'] for r in records),'branch_positions':sum(r['branch_positions'] for r in records),
        'game_weighted':game,'position_weighted':position,'phases':phases,'per_game':records}


def gap(train,test):
    import numpy as np
    rng=np.random.default_rng(20261208);out={}
    for key in ('hard_nll','smoothed_nll','brier','branch_policy_kl'):
        a=np.array([r['metrics'][key] for r in train['per_game']]);b=np.array([r['metrics'][key] for r in test['per_game']])
        bs=b[rng.integers(0,len(b),size=(6000,len(b)))].mean(1)-a[rng.integers(0,len(a),size=(6000,len(a)))].mean(1)
        out[key]={'test_minus_train':float(b.mean()-a.mean()),'bootstrap95':np.percentile(bs,[2.5,97.5]).tolist()}
    return out


def main():
    import numpy as np
    import torch
    from scripts.checkpoint_io import load_checkpoint
    from scripts.farm_io import atomic_json
    from scripts.track_elo import below_normal
    from riftlab_canonical.validation import load_bank
    from riftlab_stable.validation import holdout_seeds,flatten
    from riftlab_stable.training import smoothed_rows
    from riftlab_accel.runtime import activated,execution_settings
    from riftlab_accel.training import optimize
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=ROOT/'runs/irelia-fastplay-013')
    parser.add_argument('--fresh-run',type=Path,default=ROOT/'runs/irelia-matchplay-014')
    parser.add_argument('--iteration',type=int,default=490)
    parser.add_argument('--fresh-iteration',type=int,default=491)
    parser.add_argument('--output',type=Path,default=ROOT/'research/fit-audit-2026-12-08.json')
    args=parser.parse_args();below_normal();torch.set_num_threads(1)
    source=args.source.resolve();fresh_run=args.fresh_run.resolve();config=json.loads((source/'config.json').read_text(encoding='utf-8'))
    if args.fresh_iteration<=args.iteration:raise ValueError('Audit games must be later than the frozen model')
    train=[]
    for i in range(args.iteration-2,args.iteration+1):
        reserved=holdout_seeds(config['training']['seed'],i,16,3)
        train.extend(g for g in shard_groups(source,i,config) if g['seed'] not in reserved)
    bank,manifest=load_bank(source,config['provenance'],359)
    for g,item in zip(bank,manifest['games']):annotate(g,json.loads((source/'validation'/item['record']).read_text(encoding='utf-8')),config)
    fresh=shard_groups(fresh_run,args.fresh_iteration,config)
    assert len(train)==39 and len(fresh)==16 and not({g['seed'] for g in train+bank}&{g['seed'] for g in fresh})
    actors={g['actor_hash'] for g in train+fresh};assert len(actors)==1,'Actor shift would confound this audit'
    out={'scope':'Read-only CPU diagnostic;1torchthread; frozen models; all shadow updates stay in memory.',
        'frozen_checkpoint':args.iteration,'training_replay':[args.iteration-2,args.iteration],
        'development':'48 repeatedly selected bank games; not an untouched test set; includes historical targets',
        'fresh_test':{'iteration':args.fresh_iteration,'games':16,'none_seen_by_frozen_checkpoint':True,'same_actor':True},
        'models':{},'shadow_training':[]}
    last=None;parent=None
    for i in (359,478,args.iteration):
        model,payload=load_checkpoint(source/f'models/iter_{i:04d}.pt',provenance=config['provenance'])
        result={'recent_replay':measure(model,train),'development':measure(model,bank),'fresh':measure(model,fresh)}
        if i==args.iteration:result['generalization_gap']=gap(result['recent_replay'],result['fresh']);last=model;parent=payload
        out['models'][str(i)]=result;atomic_json(args.output,out)
        print(json.dumps({'model':i,'replay':result['recent_replay']['game_weighted'],'fresh':result['fresh']['game_weighted']}),flush=True)
    train_hash={hashlib.blake2b(r['x'][:8192].tobytes(),digest_size=16).digest() for g in train for r in g['rows']}
    out['fresh_test']['rows_with_same_value_observation_as_recent_replay']=sum(hashlib.blake2b(r['x'][:8192].tobytes(),digest_size=16).digest() in train_hash for g in fresh for r in g['rows'])
    shadow=copy.deepcopy(last);optimizer=torch.optim.AdamW(shadow.parameters(),lr=.0001,weight_decay=1e-4)
    optimizer.load_state_dict(copy.deepcopy(parent['optimizer']));rng=np.random.default_rng();rng.bit_generator.state=copy.deepcopy(parent['rng_state']['numpy'])
    rows=smoothed_rows(flatten(train),.1);done=0
    with activated(execution_settings('cpu')):
        for step in (64,128,256):
            optimize(shadow,optimizer,rows,steps=step-done,batch_size=64,rng=rng);done=step
            result={'steps':step,'training':measure(shadow,train),'fresh':measure(shadow,fresh)}
            out['shadow_training'].append(result);atomic_json(args.output,out)
            print(json.dumps({'shadow_steps':step,'training':result['training']['game_weighted'],'fresh':result['fresh']['game_weighted']}),flush=True)
    out['status']='complete';out['limitations']=['16 fresh games gives noisy game-level confidence intervals.',
        'Older checkpoints were not trained on the recent replay; that column is a fixed-set comparison for them.',
        'Soft-value target entropy and policy target entropy are not estimates of irreducible outcome/search noise.',
        'Shadow curves test extra fitting without the production selector; none of these models is adopted.',
        'No claim about optimal model capacity follows from one replay batch.']
    atomic_json(args.output,out)


if __name__=='__main__':main()
