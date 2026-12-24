"""A rotating reserved-game bank with explicitly pinned bootstrap trajectories."""
import json
from pathlib import Path

from riftlab_stable.validation import holdout_seeds
from riftlab_adaptive.validation import file_hash
from scripts.farm_io import atomic_json
from .data import read_shard,write_shard


def load_bank(run,provenance,origin):
    root=Path(run)/'validation';path=root/'bank.json'
    if not path.exists():return [],{'version':2,'origin':origin,'provenance':provenance,'games':[],'seen':[]}
    manifest=json.loads(path.read_text(encoding='utf-8'))
    if manifest.get('version')!=2 or manifest['origin']!=origin or manifest['provenance']!=provenance:
        raise ValueError('Canonical validation bank protocol differs')
    result=[];seen=set()
    for item in manifest['games']:
        name=f"{item['kind']}_{item['iteration']}_{item['seed']}"
        if item['file']!=name+'.npz' or item['record']!=name+'.json' or item['seed'] in seen:
            raise ValueError('Invalid canonical bank path or duplicate game')
        seen.add(item['seed'])
        if file_hash(root/item['file'])!=item['sha256'] or file_hash(root/item['record'])!=item['record_sha256']:
            raise ValueError('Canonical bank data or trace changed')
        rows=read_shard(root/item['file'],provenance)
        if len(rows)!=item['positions']:raise ValueError('Canonical bank length differs')
        result.append({'seed':item['seed'],'iteration':item['iteration'],'rows':rows,'kind':item['kind']})
    return result,manifest


def store_game(run,group,record,provenance,kind):
    root=Path(run)/'validation';root.mkdir(exist_ok=True)
    i,seed=group['iteration'],group['seed'];name=f'{kind}_{i}_{seed}'
    if record['seed']!=seed or record['status']!='completed' or len(record['trace'])!=len(group['rows']):
        raise ValueError('Bank game and trace differ')
    write_shard(root/(name+'.npz'),group['rows'],provenance);atomic_json(root/(name+'.json'),record)
    return {'seed':seed,'iteration':i,'kind':kind,'file':name+'.npz','sha256':file_hash(root/(name+'.npz')),
        'record':name+'.json','record_sha256':file_hash(root/(name+'.json')),'positions':len(group['rows'])}


def update_bank(run,groups,provenance,origin,cfg,base,capacity):
    run=Path(run);existing,manifest=load_bank(run,provenance,origin)
    initial=json.loads((run/'farm-init.json').read_text(encoding='utf-8'))
    bootstrap=run/'canonical-bootstrap.json'
    if file_hash(bootstrap)!=initial['bootstrap_sha256']:raise ValueError('Bootstrap reservation manifest changed')
    allowed=set(json.loads(bootstrap.read_text(encoding='utf-8'))['seeds'])
    for group in existing:
        if group['kind']=='bootstrap':
            if group['seed'] not in allowed:raise ValueError('Unregistered bootstrap game')
        elif group['iteration']<=origin or group['seed'] not in holdout_seeds(cfg['seed'],group['iteration'],cfg['games'],base.holdout_games):
            raise ValueError('Validation bank includes a training game')
    seen=set(manifest['seen']);items=manifest['games']
    for group in sorted(groups,key=lambda g:(g['iteration'],g['seed'])):
        if group['seed'] in seen:continue
        if group['iteration']<=origin or group['seed'] not in holdout_seeds(cfg['seed'],group['iteration'],cfg['games'],base.holdout_games):
            raise ValueError('New bank game was not reserved')
        record=next(json.loads(line) for line in (run/f"records/iter_{group['iteration']:04d}.jsonl").read_text(encoding='utf-8').splitlines() if json.loads(line)['seed']==group['seed'])
        items.append(store_game(run,group,record,provenance,'selfplay'));existing.append({**group,'kind':'selfplay'});seen.add(group['seed'])
    manifest.update({'games':items[-capacity:],'seen':sorted(seen)})
    atomic_json(run/'validation/bank.json',manifest)
    return existing[-capacity:]
