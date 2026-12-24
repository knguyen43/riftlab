"""Preserve learner state and original holdouts while recording new update settings."""
import json
from pathlib import Path
import secrets

from riftbound_zero import game
from riftbound_zero.network import load_checkpoint,save_checkpoint
from riftlab_accel import migrate as legacy
from riftlab_accel.runtime import assert_semantics
from riftlab_stable.runtime import provenance_for as stable_provenance
from riftlab_stable.champion import read_champion,checkpoint,publish
from riftlab_stable.validation import holdout_seeds
from scripts.farm_io import atomic_json
from . import runtime
from .validation import update_bank


def fork_run(source,target,execution,settings):
    source,target=Path(source).resolve(),Path(target).resolve()
    if target.exists() or source.parent!=target.parent or source==target:
        raise ValueError('Adaptive target must be a new sibling run')
    destination=target
    target=target.with_name(target.name+'.preparing-'+secrets.token_hex(6))
    config=json.loads((source/'config.json').read_text(encoding='utf-8'));old=config['provenance']
    if 'adaptive' in old or 'stability' not in old:raise ValueError('Adaptive migration requires an original stable run')
    base=old['stability']['settings']
    if old!=stable_provenance(game,old['game_config'],old['acceleration']['execution'],base):
        raise ValueError('Source stability code/protocol changed')
    runtime.configure(base,settings)
    old_factory,old_check=legacy.provenance_for,legacy.assert_semantics
    try:
        legacy.provenance_for=runtime.provenance_for
        legacy.assert_semantics=lambda p,m,c:assert_semantics({k:v for k,v in p.items() if k!='stability'},m,c)
        transfer=legacy.fork_run(source,target,execution)
    finally:legacy.provenance_for,legacy.assert_semantics=old_factory,old_check
    new=transfer['target_provenance'];iteration=transfer['initialization']['source_iteration']
    origin=config['initialization']['source_iteration']
    retained=read_champion(source)
    if retained is None:raise ValueError('Source has no retained champion')
    original_champion=checkpoint(source,retained)
    champion,_=load_checkpoint(original_champion,provenance=old)
    if retained['iteration']!=iteration:
        save_checkpoint(target/f"models/iter_{retained['iteration']:04d}.pt",champion,provenance=new,iteration=retained['iteration'])
    latest=target/f'models/iter_{iteration:04d}.pt';model,payload=load_checkpoint(latest,provenance=new)
    import torch
    optimizer=torch.optim.AdamW(model.parameters(),lr=.0001,weight_decay=1e-4)
    optimizer.load_state_dict(payload['optimizer'])
    for group in optimizer.param_groups:group['lr']=.0001
    save_checkpoint(latest,model,provenance=new,iteration=iteration,optimizer=optimizer,rng_state=payload['rng_state'],
        extra={'source_checkpoint_sha256':transfer['initialization']['sha256'],'explicit_change':'optimizer learning rate .001 to .0001; moments and counters preserved'})
    for name in ('farm-init.json','config.json','summary.json','migration.json'):
        path=target/name;data=json.loads(path.read_text(encoding='utf-8'))
        initial=data if name=='farm-init.json' else data['initialization']
        initial.update({'mode':'adaptive_continuation','validation_origin_iteration':origin,'reference_iteration':retained['iteration'],
            'objective_change':'learning rate .0001; maximum 64 steps; best passing 8-step prefix; 48-game policy/value validation bank',
            'optimizer_learning_rate_change':{'from':config['training']['learning_rate'],'to':.0001}})
        if name=='config.json':data['training'].update({'learning_rate':.0001,'train_steps':64})
        if name=='migration.json':data['training_objective_changed']=True
        atomic_json(path,data)
    publish(target,retained['iteration'],{'kind':'retained source champion','source_run':str(source),'source_sha256':retained['sha256']})
    target_cfg=json.loads((target/'config.json').read_text())['training']
    # Reserve the same seeds across the branch boundary. Validate every source
    # trajectory before importing its originally reserved games into the bank.
    count=(runtime.SETTINGS.validation_games+runtime.BASE.holdout_games-1)//runtime.BASE.holdout_games
    bank=[];bank_audit=[]
    for i in range(max(origin+1,iteration-count+1),iteration+1):
        rows,games=legacy.validate_replay(source,i,old)
        records=[json.loads(line) for line in (source/f'records/iter_{i:04d}.jsonl').read_text().splitlines()]
        reserved=holdout_seeds(config['training']['seed'],i,config['training']['games'],runtime.BASE.holdout_games)
        cursor=0
        for record in records:
            if record['status']!='completed':continue
            length=len(record['trace']);selected=rows[cursor:cursor+length];cursor+=length
            if record['seed'] in reserved:bank.append({'seed':record['seed'],'iteration':i,'rows':selected})
        # update_bank reads these immutable traces. Only previously absent
        # record files are copied; no inherited replay data is overwritten.
        record_destination=target/f'records/iter_{i:04d}.jsonl'
        if not record_destination.exists():record_destination.write_text((source/f'records/iter_{i:04d}.jsonl').read_text(),encoding='utf-8')
        bank_audit.append({'iteration':i,'fully_replayed_games':games,'positions':len(rows)})
    imported=update_bank(target,bank,new,origin,target_cfg,runtime.BASE,runtime.SETTINGS.validation_games)
    if len(imported)<runtime.SETTINGS.minimum_validation_games:raise ValueError('Not enough originally reserved games for migration')
    transfer=json.loads((target/'migration.json').read_text());transfer['validation_bank_import']=bank_audit
    transfer['validation_bank_games']=len(imported);atomic_json(target/'migration.json',transfer)
    atomic_json(target/'adaptive-ready.json',{'status':'ready','provenance':new,'validation_origin_iteration':origin,'validation_games':len(imported)})
    if destination.exists() or target.parent!=source.parent or destination.parent!=source.parent:
        raise ValueError('Adaptive publication target changed')
    target.rename(destination)
    return transfer
