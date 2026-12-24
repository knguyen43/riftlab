"""Evaluate small prefixes and retain the best passing policy/value update."""
import copy
import time
import numpy as np

from riftlab_accel.training import optimize as accelerated_optimize
from riftlab_stable.training import smoothed_rows
from riftlab_stable.validation import split_replay,flatten
from . import runtime
from .validation import metrics,update_bank


def snapshot(model,optimizer):
    return ({k:v.detach().cpu().clone() for k,v in model.state_dict().items()},copy.deepcopy(optimizer.state_dict()))


def restore(model,optimizer,state):
    model.load_state_dict(state[0],strict=True);optimizer.load_state_dict(state[1]);model.eval()


def optimize(model,optimizer,rows,*,steps,batch_size,rng,deadline=None):
    settings,base,ctx=runtime.SETTINGS,runtime.BASE,runtime.CONTEXT
    if settings is None or ctx is None:raise RuntimeError('Missing adaptive training context')
    train,heldout=split_replay(ctx,rows,base.holdout_games)
    bank=update_bank(ctx['run'],heldout,ctx['provenance'],ctx['source_iteration'],ctx['training'],base,settings.validation_games)
    # Fail explicitly if migration/warmup failed to provide independent games.
    if len(bank)<settings.minimum_validation_games:raise ValueError('Insufficient reserved validation games')
    before=metrics(model,bank);best=before;chosen=snapshot(model,optimizer);selected=0;done=0;chunks=[];last=None
    training_rows=smoothed_rows(flatten(train),base.value_smoothing);started=time.monotonic()
    while done<steps:
        # Geometric prefixes: 8, 16, 32, 64 with the default budget. This is
        # the same predeclared selection grid used in the frozen audit.
        count=min(settings.chunk_steps if done==0 else done,steps-done)
        result=accelerated_optimize(model,optimizer,training_rows,steps=count,batch_size=batch_size,rng=rng,deadline=deadline)
        done+=result['steps']
        if not result['steps']:break
        last=metrics(model,bank)
        eligible=(last['nll']<=before['nll']+settings.value_tolerance and
            last['policy_ce']<=before['policy_ce']+settings.policy_tolerance)
        chunks.append({'steps':done,'metrics':last,'eligible':eligible,'loss':result})
        if eligible and last['joint']<best['joint']-settings.minimum_joint_improvement:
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
            'selected_steps':selected,'checked_prefixes':[{'steps':x['steps'],'metrics':x['metrics'],'eligible':x['eligible']} for x in chunks],
            'split':'persistent reserved whole games; original reservation origin preserved; policy and value checked'}}
