"""Frozen sample-reuse sweep; no production weights/configuration are changed."""
import argparse
import copy
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import numpy as np
    import torch
    from scripts.farm_io import atomic_json
    from scripts.search_budget import copy_verified
    from scripts.elo_ladder import file_sha
    from scripts.learner_training import verify_profile, SamplingMeter, finite_state
    from scripts.fresh_learning import scheduled_holdouts
    from riftlab_canonical.data import read_shard
    from riftlab_canonical.network import load_checkpoint
    from riftlab_stable.validation import split_replay, flatten
    from riftlab_selection.training import metrics
    from riftlab_accel import runtime
    from riftlab_accel.training import optimize
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--iteration', type=int, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); run = args.run.resolve(); out = args.output.resolve()
    if (out/'summary.json').exists():
        if json.loads((out/'summary.json').read_text()).get('status') == 'complete': return
    out.mkdir(parents=True, exist_ok=True)
    config = json.loads((run/'config.json').read_text()); verify_profile(config)
    it = args.iteration; frozen = out/'snapshot'; manifest = {}
    def freeze(rel):
        destination = frozen/rel
        if destination.exists():
            if file_sha(run/rel) != file_sha(destination): raise ValueError('Frozen input changed')
            manifest[str(rel)]={'bytes':destination.stat().st_size,'sha256':file_sha(destination)}
            return
        manifest[str(rel)] = copy_verified(run/rel, destination)
    checkpoint = Path(f'models/iter_{it-1:04d}.pt'); freeze(checkpoint)
    for i in range(max(1,it-config['training']['replay_iterations']+1), it+1):
        for folder, suffix in [('data','npz'),('records','jsonl')]: freeze(Path(f'{folder}/iter_{i:04d}.{suffix}'))
    bank_path = Path(f'validation/before_iter_{it:04d}.json'); freeze(bank_path)
    bank = json.loads((frozen/bank_path).read_text())
    for item in bank['games']:
        for key in ['file','record']: freeze(Path('validation')/item[key])
    prefixes = [128,256,512,1024]
    atomic_json(out/'plan.json', {'run':str(run),'iteration':it,'prefixes':prefixes,'source_sha256':file_sha(__file__),
                'backend':'one CPU thread','selection':'Diagnostic only; no cap is automatically adopted',
                'fresh_games':'Current reserved games, not an independent hyperparameter test set', 'manifest':manifest})
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    provenance = config['provenance']; rows = []
    for i in range(max(1,it-config['training']['replay_iterations']+1), it+1): rows.extend(read_shard(frozen/f'data/iter_{i:04d}.npz',provenance))
    with scheduled_holdouts(config):
        train, heldout = split_replay({'run':frozen,'iteration':it,'source_iteration':config['initialization']['validation_origin_iteration'],
                                      'training':config['training']},rows,provenance['stability']['settings']['holdout_games'])
    fresh = [g for g in heldout if g['iteration']==it]
    history = [{'seed':x['seed'],'iteration':x['iteration'],'rows':read_shard(frozen/'validation'/x['file'],provenance)} for x in bank['games']]
    if len(fresh)!=config['initialization']['fresh_learning_continuation']['fresh_validation_games']:
        raise ValueError('Frozen fresh validation set is incomplete')
    if {g['seed'] for g in train} & {g['seed'] for g in fresh+history} or {g['seed'] for g in fresh} & {g['seed'] for g in history}:
        raise ValueError('Frozen training/fresh/historical sets overlap')
    probe = sorted(train,key=lambda g:g['seed'])[:32]
    model,payload = load_checkpoint(frozen/checkpoint,provenance=provenance)
    opt = torch.optim.AdamW(model.parameters(),lr=config['training']['learning_rate'],weight_decay=1e-4)
    opt.load_state_dict(payload['optimizer']); rng=np.random.default_rng();rng.bit_generator.state=copy.deepcopy(payload['rng_state']['numpy'])
    torch.set_rng_state(payload['rng_state']['torch']); meter=SamplingMeter(rng,train,it)
    runtime._EXECUTION=runtime.execution_settings('cpu')
    groups={'fresh':fresh,'historical':history,'training_probe':probe}
    report={'status':'running','baseline':{k:metrics(model,v,0.) for k,v in groups.items()},'results':[],
            'limits':['One frozen batch; reuse sweep is not evidence of stronger play.',
                      'CPU/GPU rounding may differ; no production settings changed.']}
    live=torch.load(run/f'models/iter_{it:04d}.pt',map_location='cpu',weights_only=True)['extra']['metrics']['training']['validation']['before']
    if any(abs(report['baseline']['fresh'][key]-live[key])>2e-6 for key in ['nll','policy_ce']):
        raise ValueError('Frozen audit baseline does not reproduce production diagnostics')
    done=0
    for prefix in prefixes:
        started=time.monotonic()
        loss=optimize(model,opt,flatten(train),steps=prefix-done,batch_size=config['training']['batch_size'],rng=meter)
        finite_state(model,opt);done=prefix
        report['results'].append({'steps':prefix,'data_usage':meter.stats(prefix,prefix,config['training']['batch_size']),
            'metrics':{k:metrics(model,v,0.) for k,v in groups.items()},'segment_seconds':time.monotonic()-started,'loss':loss})
        atomic_json(out/'summary.json',report)
    report['status']='complete';atomic_json(out/'summary.json',report)


if __name__=='__main__': main()
