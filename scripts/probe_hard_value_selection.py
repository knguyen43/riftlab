"""One fixed replay window: does aligned hard-label selection retain updates?"""
import copy
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    import numpy as np
    import torch
    from scripts.checkpoint_io import load_checkpoint
    from scripts.track_elo import below_normal
    from riftlab_canonical.validation import load_bank
    from riftlab_selection.training import metrics
    from riftlab_accel.training import optimize
    from riftlab_accel.runtime import activated,execution_settings
    from riftlab_canonical.data import read_shard
    from riftlab_stable.validation import holdout_seeds
    from riftlab_stable.training import smoothed_rows
    below_normal();torch.set_num_threads(1)
    run=ROOT/'runs/irelia-fastplay-013';config=json.loads((run/'config.json').read_text())
    bank,_=load_bank(run,config['provenance'],359)
    rows=[]
    for iteration in range(488,491):
        shard=read_shard(run/f'data/iter_{iteration:04d}.npz',config['provenance'])
        reserved=holdout_seeds(1203,iteration,16,3);cursor=0
        for line in (run/f'records/iter_{iteration:04d}.jsonl').read_text().splitlines():
            g=json.loads(line)
            if g['status']!='completed':continue
            count=len(g['trace'])
            if g['seed'] not in reserved:rows.extend(shard[cursor:cursor+count])
            cursor+=count
        assert cursor==len(shard)
    result={'scope':'CPU, frozen490 and existing replay488..490/bank490; selector pilot only, no adoption. This reused development bank is not a fresh test.', 'conditions':{}}
    for epsilon in (.1,0.):
        model,payload=load_checkpoint(run/'models/iter_0490.pt')
        opt=torch.optim.AdamW(model.parameters(),lr=.0001,weight_decay=.0001,foreach=False)
        opt.load_state_dict(copy.deepcopy(payload['optimizer']));rng=np.random.default_rng();rng.bit_generator.state=copy.deepcopy(payload['rng_state']['numpy'])
        before=metrics(model,bank,epsilon);checks=[];done=0
        best=before['selection_joint'];selected=0
        with activated(execution_settings('cpu')):
            for prefix in (1,2,4,8,16,32,64):
                optimize(model,opt,smoothed_rows(rows,epsilon),steps=prefix-done,batch_size=64,rng=rng);done=prefix
                measured=metrics(model,bank,epsilon)
                eligible=measured['nll']<=before['nll']+.02 and measured['policy_ce']<=before['policy_ce']+.01
                checks.append({'steps':prefix,'eligible':eligible,'metrics':measured})
                if eligible and measured['selection_joint']<best-1e-6:best=measured['selection_joint'];selected=prefix
        result['conditions'][str(epsilon)]={'before':before,'prefixes':checks,'selected_steps':selected}
        print(json.dumps({'epsilon':epsilon,'selected_steps':selected,'before':before,'best_objective':best}),flush=True)
    result['status']='complete'
    (ROOT/'research/hard-value-selection-probe.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':main()
