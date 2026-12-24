"""Publish an explicit champion-weight restart and re-encoded reserved bank."""
from dataclasses import asdict
from datetime import datetime,timezone
import copy
import json
from pathlib import Path
import random
import secrets

import numpy as np
import torch

from riftbound_zero import game as rules
from riftbound_zero.features import encode as legacy_encode
from riftlab_adaptive.validation import load_bank as load_old_bank,file_hash
from riftlab_farm.pool import model_hash
from riftlab_stable.champion import publish
from scripts.farm_io import atomic_json
from scripts.evaluate_strength import input_model
from .encoding import encode
from .network import CanonicalNet,load_checkpoint,save_checkpoint
from .runtime import provenance_for
from .validation import store_game


def initialize(source,target,execution,base,settings):
    source,target=Path(source).resolve(),Path(target).resolve()
    if target.exists() or target==source or target.parent!=source.parent:raise ValueError('Restart target must be a new sibling run')
    source_config=json.loads((source/'config.json').read_text(encoding='utf-8'))
    if 'canonical' in source_config['provenance']:raise ValueError('Use the original legacy champion as restart source')
    checkpoint=source/'models/iter_0358.pt';info=input_model(checkpoint)
    original,payload=load_checkpoint(checkpoint,provenance=source_config['provenance'])
    if payload['iteration']!=358:raise ValueError('Restart source is not champion 358')
    training=copy.deepcopy(source_config['training']);training['seed']=731
    game_config=source_config['provenance']['game_config']
    provenance=provenance_for(None,game_config,execution,base,settings)
    staging=target.with_name(target.name+'.preparing-'+secrets.token_hex(6));staging.mkdir()
    model=CanonicalNet(copy.deepcopy(original)).eval()
    assert all(torch.equal(v,model.core.state_dict()[k]) for k,v in original.state_dict().items())
    old_origin=source_config['initialization'].get('validation_origin_iteration',source_config['initialization']['source_iteration'])
    groups,old_manifest=load_old_bank(source,source_config['provenance'],old_origin)
    items=[];audit=[]
    for group,item in list(zip(groups,old_manifest))[-settings.validation_games:]:
        record_path=source/'validation'/item['record'];record=json.loads(record_path.read_text(encoding='utf-8'))
        if len(group['rows'])!=len(record['trace']):raise ValueError('Reserved source length differs')
        game=rules.Game(record['seed'],game_config);converted=[]
        for row,step in zip(group['rows'],record['trace']):
            if game.to_move!=step['player'] or tuple(game.legal())!=tuple(row['legal']) or not np.array_equal(row['x'],legacy_encode(game,game.to_move)):
                raise ValueError('Reserved source observation or action differs')
            expected=np.asarray([record['outcome'][game.to_move],record['outcome'][1-game.to_move]],np.float32)
            if not np.array_equal(expected,row['value']):raise ValueError('Reserved source outcome label differs')
            converted.append({**row,'x':encode(game,game.to_move)})
            if list(game.step(step['action']))!=step['chance']:raise ValueError('Reserved source revelation differs')
        if not game.over or game.aborted or game.result()!=record['outcome'] or len(converted)!=len(record['trace']):
            raise ValueError('Reserved source game is not a complete replay')
        item_new=store_game(staging,{**group,'rows':converted},record,provenance,'bootstrap');items.append(item_new)
        audit.append({'seed':group['seed'],'source_iteration':group['iteration'],'source_data_sha256':item['sha256'],
            'source_record_sha256':item['record_sha256'],'positions':len(converted),'target_data_sha256':item_new['sha256']})
    if len(items)<settings.minimum_validation_games:raise ValueError('Insufficient reserved bootstrap games')
    atomic_json(staging/'canonical-bootstrap.json',{'source':str(source),'source_origin':old_origin,'seeds':[i['seed'] for i in items],'audit':audit})
    initialization={'mode':'canonical_champion_restart','source':str(source),'checkpoint':str(checkpoint),'sha256':info['sha256'],
        'source_iteration':358,'reference_iteration':358,'validation_origin_iteration':358,'optimizer_steps':0,
        'optimizer':'fresh for changed representation','rng':'fresh independent seed 731','replay':'empty; reserved validation only is converted',
        'replay_positions':0,'bootstrap_games':len(items),'bootstrap_positions':sum(i['positions'] for i in items),
        'bootstrap_sha256':file_hash(staging/'canonical-bootstrap.json'),'source_core_model_sha256':model_hash(original),
        'objective_change':'canonical observable card graph and action map; greedy visits/prior ties; core parameters copied exactly'}
    atomic_json(staging/'validation/bank.json',{'version':2,'origin':358,'provenance':provenance,'games':items,'seen':[i['seed'] for i in items]})
    optimizer=torch.optim.AdamW(model.parameters(),lr=training['learning_rate'],weight_decay=1e-4)
    rng={'python':random.Random(731).getstate(),'numpy':np.random.default_rng(731).bit_generator.state,'torch':torch.Generator().manual_seed(731).get_state()}
    save_checkpoint(staging/'models/iter_0358.pt',model,provenance=provenance,iteration=358,optimizer=optimizer,rng_state=rng,
        extra={'champion_transfer_source_sha256':info['sha256'],'core_weights_exact':True})
    atomic_json(staging/'farm-init.json',initialization)
    atomic_json(staging/'config.json',{'format':'riftbound-zero-reference-run','version':1,'training':training,'provenance':provenance,'initialization':initialization})
    atomic_json(staging/'summary.json',{'format':'riftbound-zero-reference-summary','version':1,'status':'initialized','backend':'zero-core-python-reference-puct',
        'provenance':provenance,'latest_iteration':358,'latest_checkpoint':'models/iter_0358.pt','requested_iterations':358,'metrics':[],'initialization':initialization,'trained':True})
    publish(staging,358,{'kind':'canonicalized champion 358 restart','source_run':str(source),'source_checkpoint_sha256':info['sha256'],
        'note':'Neural tensors copied exactly. Changed encoding and tie-breaking mean changed behavior; ratings use a separate protocol.'})
    report={'status':'passed','at':datetime.now(timezone.utc).isoformat(),'initialization':initialization,'source_provenance':source_config['provenance'],
        'target_provenance':provenance,'bootstrap_audit':audit,'core_weights_exact':True}
    atomic_json(staging/'migration.json',report);atomic_json(staging/'canonical-ready.json',{'status':'ready','provenance':provenance})
    if target.exists() or staging.parent!=source.parent or target.parent!=source.parent:raise ValueError('Restart publication path changed')
    staging.rename(target)
    return report
