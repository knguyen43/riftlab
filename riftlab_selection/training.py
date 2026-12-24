"""Match selection labels to training while preserving hard-outcome guards."""
import time

import numpy as np
import torch
import torch.nn.functional as F

from riftlab_accel.training import optimize as accelerated_optimize
from riftlab_adaptive import runtime
from riftlab_adaptive.training import snapshot,restore
from riftlab_canonical.validation import update_bank
from riftlab_stable.training import smoothed_rows
from riftlab_stable.validation import split_replay,flatten


def metrics(model,groups,epsilon=.1):
    """Equal-game metrics; exact labels remain available for the safety gate."""
    if not groups:raise ValueError('No selection validation games')
    values=[];positions=0;model.eval()
    with torch.no_grad():
        for group in groups:
            rows=group['rows']
            if not rows:raise ValueError('Empty selection validation game')
            totals=np.zeros(4,dtype=np.float64)
            for start in range(0,len(rows),256):
                chunk=rows[start:start+256];n=len(chunk);positions+=n
                x=torch.from_numpy(np.stack([r['x'] for r in chunk]))
                target=torch.from_numpy(np.stack([r['value'] for r in chunk]))
                logits,value,_=model(x,torch.full((n,),2,dtype=torch.long));lp=F.log_softmax(value,1)
                hard=-(target*lp).sum(1)
                soft=-(((1-epsilon)*target+epsilon*.5)*lp).sum(1)
                policy=torch.zeros_like(logits);legal=torch.zeros_like(logits,dtype=torch.bool)
                for j,row in enumerate(chunk):
                    policy[j,list(row['legal'])]=torch.from_numpy(row['policy']);legal[j,list(row['legal'])]=True
                ce=-(policy*F.log_softmax(logits.masked_fill(~legal,-1e9),1)).sum(1)
                brier=(torch.softmax(value,1)[:,0]-target[:,0]).square()
                totals+=np.array([v.double().sum().item() for v in (hard,soft,ce,brier)])
            values.append(totals/len(rows))
    result=np.asarray(values)
    if not np.isfinite(result).all():raise ValueError('Non-finite selection validation metrics')
    hard,soft,policy,brier=result.mean(0).tolist()
    return {'games':len(groups),'positions':positions,'nll':hard,'smoothed_nll':soft,'policy_ce':policy,
        'brier':brier,'joint':hard+policy,'selection_joint':soft+policy}


def optimize(model,optimizer,rows,*,steps,batch_size,rng,deadline=None):
    settings,base,ctx=runtime.SETTINGS,runtime.BASE,runtime.CONTEXT
    if settings is None or base is None or ctx is None:raise RuntimeError('Missing selection training context')
    train,heldout=split_replay(ctx,rows,base.holdout_games)
    bank=update_bank(ctx['run'],heldout,ctx['provenance'],ctx['source_iteration'],ctx['training'],base,settings.validation_games)
    if len(bank)<settings.minimum_validation_games:raise ValueError('Insufficient reserved selection games')
    before=metrics(model,bank,base.value_smoothing);best=before;chosen=snapshot(model,optimizer)
    selected=done=0;chunks=[];last=None;started=time.monotonic()
    training_rows=smoothed_rows(flatten(train),base.value_smoothing)
    while done<steps:
        # Check 1,2,4,8,..., and the final partial prefix for any positive budget.
        count=min(1 if done==0 else done,steps-done)
        result=accelerated_optimize(model,optimizer,training_rows,steps=count,batch_size=batch_size,rng=rng,deadline=deadline)
        done+=result['steps']
        if not result['steps']:break
        last=metrics(model,bank,base.value_smoothing)
        eligible=(last['nll']<=before['nll']+settings.value_tolerance and
            last['policy_ce']<=before['policy_ce']+settings.policy_tolerance)
        chunks.append({'steps':done,'metrics':last,'eligible':eligible,'loss':result})
        if eligible and last['selection_joint']<best['selection_joint']-settings.minimum_joint_improvement:
            selected=done;chosen=snapshot(model,optimizer);best=last
        if result['steps']<count:break
    restore(model,optimizer,chosen)
    def average(key):return sum(x['loss'][key]*x['loss']['steps'] for x in chunks)/done if done else None
    return {'steps':done,'accepted_steps':selected,'accepted_update':selected>0,'samples':len(training_rows),
        'policy_loss':average('policy_loss'),'value_loss':average('value_loss'),'total_loss':average('total_loss'),
        'gradient_norm':average('gradient_norm'),'backend':chunks[-1]['loss']['backend'] if chunks else None,
        'device':chunks[-1]['loss']['device'] if chunks else None,'seconds':time.monotonic()-started,
        'training_games':len(train),'value_smoothing':base.value_smoothing,'learning_rate':optimizer.param_groups[0]['lr'],
        'validation':{'before':before,'candidate':last or before,'retained':best,'guard_enabled':True,'accepted':selected>0,
            'nll_tolerance':settings.value_tolerance,'policy_tolerance':settings.policy_tolerance,
            'selected_steps':selected,'selection_objective':'smoothed value CE + policy CE; equal weight per game',
            'checked_prefixes':[{'steps':x['steps'],'metrics':x['metrics'],'eligible':x['eligible']} for x in chunks],
            'split':'persistent reserved whole games; exact outcome and policy guards; matching model/Adam rollback'}}
