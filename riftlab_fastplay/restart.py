"""Preserve learned state while publishing a versioned search continuation."""
import copy
from datetime import datetime,timezone
import json
from pathlib import Path
import secrets

import numpy as np
import torch

from riftlab_canonical.game import Game
from riftlab_canonical.data import read_shard,write_shard
from riftlab_canonical.validation import load_bank,store_game
from riftlab_adaptive.validation import file_hash
from riftlab_farm.pool import model_hash
from riftlab_stable.champion import read_champion,checkpoint as champion_checkpoint,publish
from scripts.evaluate_strength import input_model
from scripts.farm_io import atomic_json
from .runtime import provenance_for


def _verify_record(record,rows,game_config):
    complete=record['status']=='completed'
    if len(rows)!=(len(record['trace']) if complete else 0):raise ValueError('Replay/game boundaries differ')
    game=Game(record['seed'],game_config)
    for i,step in enumerate(record['trace']):
        if game.over or game.to_move!=step['player'] or step['action'] not in game.legal():raise ValueError('Replay decision differs')
        if complete:
            row=rows[i]
            if row['player']!=game.to_move or tuple(row['legal'])!=tuple(game.legal()):raise ValueError('Replay legal menu differs')
            if not np.array_equal(row['x'],game.encode(game.to_move)):raise ValueError('Replay observation differs')
            z=np.asarray([record['outcome'][game.to_move],record['outcome'][1-game.to_move]],np.float32)
            if not np.array_equal(row['value'],z):raise ValueError('Replay terminal label differs')
        if list(game.step(step['action']))!=step['chance']:raise ValueError('Replay revelation differs')
    if complete and (not game.over or game.aborted or game.result()!=record['outcome'] or game.termination_reason!=record['termination_reason']):
        raise ValueError('Replay terminal result differs')
    if not complete and record['outcome'] is not None:raise ValueError('Unfinished replay contains an outcome')


def initialize(source,target,execution,base,settings):
    from .network import load_checkpoint,save_checkpoint
    source,target=Path(source).resolve(),Path(target).resolve()
    if target.exists() or target==source or target.parent!=source.parent:raise ValueError('Fast-play transfer requires a new sibling run')
    config=json.loads((source/'config.json').read_text(encoding='utf-8'))
    if 'selection' not in config['provenance'] or 'fastplay' in config['provenance']:
        raise ValueError('Fast-play continuation requires a selection source run')
    summary=json.loads((source/'summary.json').read_text(encoding='utf-8'));iteration=summary['latest_iteration']
    path=source/'models'/f'iter_{iteration:04d}.pt';info=input_model(path)
    model,payload=load_checkpoint(path,provenance=config['provenance'])
    if payload['iteration']!=iteration or not payload.get('optimizer') or not payload.get('rng_state'):
        raise ValueError('Missing committed learner optimizer/RNG state')
    training=copy.deepcopy(config['training']);p=provenance_for(None,config['provenance']['game_config'],execution,base,settings)
    optimizer=torch.optim.AdamW(model.parameters(),lr=training['learning_rate'],weight_decay=1e-4)
    optimizer.load_state_dict(copy.deepcopy(payload['optimizer']))
    counts={int(v['step']) for v in optimizer.state.values()}
    if len(counts)!=1:raise ValueError('Inconsistent learner optimizer counters')
    if any(g['lr']!=training['learning_rate'] for g in optimizer.param_groups):raise ValueError('Learner learning rate differs')
    optimizer_steps=next(iter(counts));origin=config['initialization']['validation_origin_iteration']
    champion=read_champion(source)
    if not champion:raise ValueError('Missing retained source champion')
    champ_path=champion_checkpoint(source,champion)
    champ_model,champ_payload=load_checkpoint(champ_path,provenance=config['provenance'])
    staging=target.with_name(target.name+'.preparing-'+secrets.token_hex(6));staging.mkdir()
    replay_audit=[];replay_positions=0
    for i in range(max(1,iteration-training['replay_iterations']+1),iteration+1):
        data=source/f'data/iter_{i:04d}.npz';records=source/f'records/iter_{i:04d}.jsonl'
        if not data.exists() and not records.exists():continue
        if not data.exists() or not records.exists():raise ValueError('Incomplete source replay shard')
        rows=read_shard(data,config['provenance']);text=records.read_text(encoding='utf-8');cursor=0;games=0
        for line in text.splitlines():
            if not line:continue
            record=json.loads(line);n=len(record['trace']) if record['status']=='completed' else 0
            _verify_record(record,rows[cursor:cursor+n],p['game_config']);cursor+=n;games+=record['status']=='completed'
        if cursor!=len(rows):raise ValueError('Unassigned source replay rows')
        (staging/'data').mkdir(exist_ok=True);(staging/'records').mkdir(exist_ok=True)
        write_shard(staging/f'data/iter_{i:04d}.npz',rows,p)
        (staging/f'records/iter_{i:04d}.jsonl').write_text(text,encoding='utf-8')
        replay_positions+=len(rows);replay_audit.append({'iteration':i,'games':games,'positions':len(rows),
            'source_data_sha256':file_hash(data),'source_records_sha256':file_hash(records),'target_data_sha256':file_hash(staging/f'data/iter_{i:04d}.npz')})
    groups,manifest=load_bank(source,config['provenance'],origin)
    if len(groups)<settings.minimum_validation_games:raise ValueError('Insufficient reserved source games')
    items=[];bank_audit=[]
    for group,item in list(zip(groups,manifest['games']))[-settings.validation_games:]:
        record=json.loads((source/'validation'/item['record']).read_text(encoding='utf-8'))
        if record['status']!='completed':raise ValueError('Unfinished reserved source game')
        _verify_record(record,group['rows'],p['game_config'])
        transferred=store_game(staging,group,record,p,'bootstrap');items.append(transferred)
        bank_audit.append({'seed':group['seed'],'source_iteration':group['iteration'],'positions':len(group['rows']),
            'source_data_sha256':item['sha256'],'source_record_sha256':item['record_sha256'],'target_data_sha256':transferred['sha256']})
    atomic_json(staging/'canonical-bootstrap.json',{'source':str(source),'source_origin':origin,'seeds':[g['seed'] for g in items],'audit':bank_audit})
    init={'mode':'fastplay_continuation','source':str(source),'checkpoint':str(path),'sha256':info['sha256'],
        'source_iteration':iteration,'reference_iteration':champion['iteration'],'validation_origin_iteration':origin,'optimizer_steps':optimizer_steps,
        'optimizer':'latest learner Adam moments/counters preserved exactly','rng':'all source Python/NumPy/Torch RNG states preserved',
        'replay':'recent full-menu replay verified and resealed; original holdout reservations preserved',
        'replay_positions':replay_positions,'replay_iterations':[x['iteration'] for x in replay_audit],
        'bootstrap_games':len(items),'bootstrap_positions':sum(g['positions'] for g in items),
        'bootstrap_sha256':file_hash(staging/'canonical-bootstrap.json'),'source_model_sha256':model_hash(model),
        'objective_change':'selection unchanged; skip forced-root search and collapse provably interchangeable rune search choices'}
    atomic_json(staging/'validation/bank.json',{'version':2,'origin':origin,'provenance':p,'games':items,
        'seen':sorted(set(manifest['seen'])|{g['seed'] for g in items})})
    # Source extra.metrics must not migrate: the trainer would recover it as a
    # new-run update and count it a second time on top of optimizer_steps.
    save_checkpoint(staging/f'models/iter_{iteration:04d}.pt',model,provenance=p,iteration=iteration,optimizer=optimizer,
        rng_state=copy.deepcopy(payload['rng_state']),extra={'continuation_source_sha256':info['sha256'],'model_weights_exact':True,'optimizer_rng_preserved':True})
    if champion['iteration']!=iteration:
        champ_optimizer=None
        if champ_payload.get('optimizer'):
            champ_optimizer=torch.optim.AdamW(champ_model.parameters(),lr=training['learning_rate'],weight_decay=1e-4)
            champ_optimizer.load_state_dict(copy.deepcopy(champ_payload['optimizer']))
        save_checkpoint(staging/f"models/iter_{champion['iteration']:04d}.pt",champ_model,provenance=p,iteration=champion['iteration'],
            optimizer=champ_optimizer,rng_state=copy.deepcopy(champ_payload.get('rng_state',{})),
            extra={'retained_champion_source_sha256':file_hash(champ_path),'model_weights_exact':True})
    atomic_json(staging/'farm-init.json',init)
    atomic_json(staging/'config.json',{'format':'riftbound-zero-reference-run','version':1,'training':training,'provenance':p,'initialization':init})
    atomic_json(staging/'summary.json',{'format':'riftbound-zero-reference-summary','version':1,'status':'initialized','backend':'zero-core-python-reference-puct',
        'provenance':p,'latest_iteration':iteration,'latest_checkpoint':f'models/iter_{iteration:04d}.pt','requested_iterations':iteration,'metrics':[],'initialization':init,'trained':True})
    publish(staging,champion['iteration'],{'kind':'retained champion transferred across fast-play protocol','source_run':str(source),
        'source_checkpoint_sha256':file_hash(champ_path),'note':'Same retained weights; forced and equivalent-action search protocol now versioned separately.'})
    report={'status':'passed','at':datetime.now(timezone.utc).isoformat(),'initialization':init,'source_provenance':config['provenance'],
        'target_provenance':p,'replay_audit':replay_audit,'bootstrap_audit':bank_audit,'model_weights_exact':True,'optimizer_rng_preserved':True}
    atomic_json(staging/'migration.json',report);atomic_json(staging/'fastplay-ready.json',{'status':'ready','provenance':p})
    if target.exists() or staging.parent!=source.parent or target.parent!=source.parent:raise ValueError('Continuation publication path changed')
    staging.rename(target)
    return report
