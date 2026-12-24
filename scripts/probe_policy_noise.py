"""Separate repeated teacher-target variability from policy mismatch, on CPU."""
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def main():
    import numpy as np
    import torch
    from scripts.checkpoint_io import load_checkpoint,Evaluator
    from scripts.track_elo import below_normal
    from riftlab_canonical.game import Game
    from riftlab_fastplay.choices import action_groups
    from riftlab_fastplay.search import search
    below_normal();torch.set_num_threads(1)
    source=ROOT/'runs/irelia-fastplay-013';fresh=ROOT/'runs/irelia-matchplay-014'
    c=json.loads((source/'config.json').read_text(encoding='utf-8'))
    actor,_=load_checkpoint(source/'models/iter_0359.pt');learner,_=load_checkpoint(source/'models/iter_0490.pt')
    teacher,current=Evaluator(actor),Evaluator(learner);positions=[]
    kinds={'window','priority','move_destination','move_group','cast_target','trigger_target','legend_choose','combat_target'}
    records=[json.loads(x) for x in (fresh/'records/iter_0491.jsonl').read_text(encoding='utf-8').splitlines()][:4]
    for record in records:
        g=Game(record['seed'],c['provenance']['game_config']);options=[]
        for index,step in enumerate(record['trace']):
            groups=action_groups(g)
            if g.decision['kind'] in kinds and 2<=len(groups)<=12:
                key=hashlib.sha256(f"noise-probe-v1:{record['seed']}:{index}".encode()).digest()
                options.append((key,index,g.clone()))
            g.step(step['action'])
        positions.extend((record['seed'],index,state) for _,index,state in sorted(options,key=lambda x:x[0])[:5])
    def kl(p,q):
        keep=p>0
        return float(np.sum(p[keep]*(np.log(p[keep])-np.log(np.maximum(q[keep],1e-30)))))
    rows=[]
    for number,(seed,index,g) in enumerate(positions):
        legal=g.legal();groups=action_groups(g);indices={a:i for i,a in enumerate(legal)}
        def aggregate(p):
            p=np.asarray([sum(p[indices[a]] for a in group) for group in groups],np.float64)
            return p/p.sum()
        target=[]
        for repeat in range(8):
            result=search(g,teacher,simulations=16,seed=7_311_000+number*101+repeat,selfplay=True,need_value=False)
            target.append(aggregate(result.policy))
        target=np.asarray(target);mean=target.mean(0)
        old=aggregate(teacher(g.encode(g.to_move),legal)[0]);new=aggregate(current(g.encode(g.to_move),legal)[0])
        noise=float(np.mean([kl(p,mean) for p in target]));mismatch=kl(mean,new)
        rows.append({'seed':seed,'decision':index,'kind':g.decision['kind'],'effective_choices':len(groups),
            'within_position_target_variability':noise,'learner_to_mean_teacher_KL':mismatch,
            'actor_to_mean_teacher_KL':kl(mean,old),'learner_mean_single_target_KL':float(np.mean([kl(p,new) for p in target])),
            'decomposition_error':abs(float(np.mean([kl(p,new) for p in target]))-noise-mismatch)})
    keys=('within_position_target_variability','learner_to_mean_teacher_KL','actor_to_mean_teacher_KL','learner_mean_single_target_KL')
    means={key:float(np.mean([r[key] for r in rows])) for key in keys}
    report={'scope':'CPU-only repeated-target diagnostic;20 branching states from4 fresh games;8 independent16-simulation exploratory searches per state. Finite-sample variability is not a theoretical irreducible floor.',
        'frozen_actor':359,'frozen_learner':490,'means':means,'variability_share_of_empirical_single_target_KL':means['within_position_target_variability']/means['learner_mean_single_target_KL'],
        'positions':rows,'limitations':['Small purposive sample of substantive nonforced decisions, not all policy rows.',
            'Exploration and sampled hidden worlds both contribute to variability.',
            'The estimated mean teacher remains noisy with8 repeats; residual mismatch is not proof of insufficient network capacity.']}
    (ROOT/'research/policy-noise-fit-audit.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'positions':len(rows),'means':means,'variability_share':report['variability_share_of_empirical_single_target_KL']}))


if __name__=='__main__':main()
