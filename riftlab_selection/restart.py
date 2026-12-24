"""Stage an exact canonical359 model/Adam transfer with reserved-only data."""
import copy
from datetime import datetime,timezone
import json
from pathlib import Path
import random
import secrets

import numpy as np
import torch

from riftlab_canonical.game import Game
from riftlab_canonical.network import load_checkpoint,save_checkpoint
from riftlab_canonical.validation import load_bank,store_game
from riftlab_adaptive.validation import file_hash
from riftlab_farm.pool import model_hash
from riftlab_stable.champion import publish
from scripts.evaluate_strength import input_model
from scripts.farm_io import atomic_json
from .runtime import provenance_for


def initialize(source,target,execution,base,settings):
    source,target=Path(source).resolve(),Path(target).resolve()
    if target.exists() or target==source or target.parent!=source.parent:raise ValueError('Selection restart requires a new sibling run')
    config=json.loads((source/'config.json').read_text(encoding='utf-8'))
    if 'canonical' not in config['provenance'] or 'selection' in config['provenance']:
        raise ValueError('Selection restart requires a canonical source run')
    path=source/'models/iter_0359.pt';info=input_model(path)
    original,payload=load_checkpoint(path,provenance=config['provenance'])
    if payload['iteration']!=359 or not payload.get('optimizer'):raise ValueError('Missing champion359 model/optimizer')
    training=copy.deepcopy(config['training']);training['seed']=1203
    p=provenance_for(None,config['provenance']['game_config'],execution,base,settings)
    model=copy.deepcopy(original).eval()
    assert all(torch.equal(v,model.state_dict()[k]) for k,v in original.state_dict().items())
    optimizer=torch.optim.AdamW(model.parameters(),lr=training['learning_rate'],weight_decay=1e-4)
    optimizer.load_state_dict(copy.deepcopy(payload['optimizer']))
    counts={int(v['step']) for v in optimizer.state.values()}
    if len(counts)!=1 or next(iter(counts))<1:raise ValueError('Inconsistent champion359 optimizer counters')
    if any(g['lr']!=training['learning_rate'] for g in optimizer.param_groups):raise ValueError('Source optimizer learning rate differs')
    optimizer_steps=next(iter(counts))
    old_origin=config['initialization']['validation_origin_iteration']
    groups,manifest=load_bank(source,config['provenance'],old_origin)
    if len(groups)<settings.minimum_validation_games:raise ValueError('Insufficient reserved source games')
    staging=target.with_name(target.name+'.preparing-'+secrets.token_hex(6));staging.mkdir()
    items=[];audit=[]
    for group,item in list(zip(groups,manifest['games']))[-settings.validation_games:]:
        record=json.loads((source/'validation'/item['record']).read_text(encoding='utf-8'))
        if record['status']!='completed' or len(group['rows'])!=len(record['trace']):raise ValueError('Invalid reserved trajectory')
        game=Game(record['seed'],p['game_config'])
        for row,step in zip(group['rows'],record['trace']):
            if game.to_move!=step['player'] or row['player']!=game.to_move or tuple(game.legal())!=tuple(row['legal']):
                raise ValueError('Reserved player or actions differ')
            if not np.array_equal(row['x'],game.encode(game.to_move)):raise ValueError('Reserved observation differs')
            z=np.asarray([record['outcome'][game.to_move],record['outcome'][1-game.to_move]],np.float32)
            if not np.array_equal(row['value'],z):raise ValueError('Reserved terminal label differs')
            if list(game.step(step['action']))!=step['chance']:raise ValueError('Reserved revelation differs')
        if not game.over or game.aborted or game.result()!=record['outcome'] or game.termination_reason!=record['termination_reason']:
            raise ValueError('Reserved terminal result differs')
        transferred=store_game(staging,group,record,p,'bootstrap');items.append(transferred)
        audit.append({'seed':group['seed'],'source_iteration':group['iteration'],'positions':len(group['rows']),
            'source_data_sha256':item['sha256'],'source_record_sha256':item['record_sha256'],'target_data_sha256':transferred['sha256']})
    atomic_json(staging/'canonical-bootstrap.json',{'source':str(source),'source_origin':old_origin,'seeds':[g['seed'] for g in items],'audit':audit})
    init={'mode':'selection_champion_restart','source':str(source),'checkpoint':str(path),'sha256':info['sha256'],
        'source_iteration':359,'reference_iteration':359,'validation_origin_iteration':359,'optimizer_steps':optimizer_steps,
        'optimizer':'champion359 Adam moments/counters preserved exactly','rng':'fresh independent seed1203',
        'replay':'empty; reserved validation only transferred','replay_positions':0,'bootstrap_games':len(items),
        'bootstrap_positions':sum(g['positions'] for g in items),'bootstrap_sha256':file_hash(staging/'canonical-bootstrap.json'),
        'source_model_sha256':model_hash(original),'objective_change':'selection only:1/2/4/8/16/32/64 prefixes and smoothed-value plus policy score; original hard safety limits'}
    atomic_json(staging/'validation/bank.json',{'version':2,'origin':359,'provenance':p,'games':items,'seen':[g['seed'] for g in items]})
    rng={'python':random.Random(1203).getstate(),'numpy':np.random.default_rng(1203).bit_generator.state,'torch':torch.Generator().manual_seed(1203).get_state()}
    save_checkpoint(staging/'models/iter_0359.pt',model,provenance=p,iteration=359,optimizer=optimizer,rng_state=rng,
        extra={'champion_transfer_source_sha256':info['sha256'],'model_weights_exact':True,'optimizer_state_preserved':True})
    atomic_json(staging/'farm-init.json',init)
    atomic_json(staging/'config.json',{'format':'riftbound-zero-reference-run','version':1,'training':training,'provenance':p,'initialization':init})
    atomic_json(staging/'summary.json',{'format':'riftbound-zero-reference-summary','version':1,'status':'initialized','backend':'zero-core-python-reference-puct',
        'provenance':p,'latest_iteration':359,'latest_checkpoint':'models/iter_0359.pt','requested_iterations':359,'metrics':[],'initialization':init,'trained':True})
    publish(staging,359,{'kind':'selection-only champion359 restart','source_run':str(source),'source_checkpoint_sha256':info['sha256'],
        'note':'Same model, architecture, Adam state, actor and search protocol. Separate training-selection provenance/rating pool.'})
    report={'status':'passed','at':datetime.now(timezone.utc).isoformat(),'initialization':init,'source_provenance':config['provenance'],
        'target_provenance':p,'bootstrap_audit':audit,'model_weights_exact':True,'optimizer_state_preserved':True}
    atomic_json(staging/'migration.json',report);atomic_json(staging/'selection-ready.json',{'status':'ready','provenance':p})
    if target.exists() or staging.parent!=source.parent or target.parent!=source.parent:raise ValueError('Restart publication path changed')
    staging.rename(target)
    return report
