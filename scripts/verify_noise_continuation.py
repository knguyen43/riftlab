"""Read-only state/payload comparison for the run016 continuation."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def equal_tree(left,right):
    import torch
    if isinstance(left,torch.Tensor):return torch.equal(left,right)
    if isinstance(left,dict):return left.keys()==right.keys() and all(equal_tree(v,right[k]) for k,v in left.items())
    if isinstance(left,(list,tuple)):return len(left)==len(right) and all(equal_tree(a,b) for a,b in zip(left,right))
    return left==right


def array_payloads(path):
    """Hash unchanged compressed members without decompressing large features."""
    result={}
    with zipfile.ZipFile(path) as archive,Path(path).open('rb') as stream:
        names=archive.namelist()
        assert len(names)==len(set(names)) and names.count('provenance.npy')==1
        for info in archive.infolist():
            if info.filename=='provenance.npy':continue
            stream.seek(info.header_offset);header=stream.read(30)
            assert header[:4]==b'PK\x03\x04'
            name_size,extra_size=struct.unpack_from('<HH',header,26)
            stream.seek(name_size+extra_size,1);remaining=info.compress_size;digest=hashlib.sha256()
            while remaining:
                block=stream.read(min(1<<20,remaining));assert block
                digest.update(block);remaining-=len(block)
            result[info.filename]=(info.compress_type,info.file_size,info.compress_size,info.CRC,digest.hexdigest())
    return result


def verify(target):
    import torch
    from scripts.farm_io import atomic_json
    from scripts.elo_ladder import file_sha
    from scripts.evaluate_strength import input_model
    torch.set_num_threads(1)
    target=Path(target);migration=json.loads((target/'migration.json').read_text())
    source=Path(migration['source']);old=json.loads((source/'config.json').read_text());new=json.loads((target/'config.json').read_text())
    assert old['training']==new['training']
    expected=dict(old['provenance']);expected['selfplay_noise']=new['provenance']['selfplay_noise']
    assert expected==new['provenance'] and expected['selfplay_noise']['fraction']==.1
    models=0
    for name,digest in migration['source_checkpoint_hashes'].items():
        assert file_sha(source/'models'/name)==digest
        a=torch.load(source/'models'/name,map_location='cpu',weights_only=True)
        b=torch.load(target/'models'/name,map_location='cpu',weights_only=True)
        for key in ('state_dict','optimizer','rng_state'):assert equal_tree(a[key],b[key]),(name,key)
        models+=1
    archives=0
    for directory in ('data','validation'):
        for path in (source/directory).glob('*.npz'):
            assert array_payloads(path)==array_payloads(target/directory/path.name),path.name
            archives+=1
    assert (target/'metrics.jsonl').read_bytes().startswith((source/'metrics.jsonl').read_bytes())
    for path in (source/'records').glob('*.jsonl'):assert file_sha(path)==file_sha(target/'records'/path.name)
    a=json.loads((source/'validation/bank.json').read_text());b=json.loads((target/'validation/bank.json').read_text())
    # The live rotating bank can already contain newly reserved games.
    assert set(a['seen'])<=set(b['seen']) and a['origin']==b['origin']
    for item in a['games']:
        assert file_sha(target/'validation'/item['record'])==item['record_sha256']
    old_pool=json.loads((source/'elo/active.json').read_text())['pool'];new_pool=json.loads((target/'elo/active.json').read_text())['pool']
    a=json.loads((source/'elo'/old_pool/'state.json').read_text());b=json.loads((target/'elo'/new_pool/'state.json').read_text())
    for key,value in a['matches'].items():assert b['matches'][key]==value
    for path in (source/'elo'/old_pool/'matches').glob('*.json'):assert file_sha(path)==file_sha(target/'elo'/new_pool/'matches'/path.name)
    input_model(target/f"models/iter_{migration['source_iteration']:04d}.pt")
    result={'status':'passed','source_iteration':migration['source_iteration'],'numbered_models_adam_rng_exact':models,
        'replay_validation_archives_compressed_array_payloads_exact':archives,'source_checkpoint_files_unchanged':True,
        'historical_metrics_and_records_exact':True,'validation_reservations_exact':True,'elo_pairs_preserved':len(a['matches']),
        'only_algorithm_change':'Exploratory self-play root noise .25 -> .10','training_configuration_otherwise_unchanged':True}
    atomic_json(ROOT/'research/noise-release-validation.json',result)
    print(json.dumps(result),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-noise-016')
    verify(parser.parse_args().run.resolve())
