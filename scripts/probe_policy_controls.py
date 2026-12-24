"""CPU controls for root noise, search budget and hidden-world sampling."""
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import numpy as np
    import torch
    from scripts.checkpoint_io import load_checkpoint, Evaluator
    from scripts.track_elo import below_normal
    from riftlab_canonical.game import Game
    from riftlab_fastplay.choices import action_groups
    from riftlab_fastplay.search import search

    below_normal()
    torch.set_num_threads(1)
    source = ROOT / 'runs/irelia-fastplay-013'
    fresh = ROOT / 'runs/irelia-matchplay-014'
    config = json.loads((source/'config.json').read_text())
    actor,_ = load_checkpoint(source/'models/iter_0359.pt')
    learner,_ = load_checkpoint(source/'models/iter_0490.pt')
    teacher,current = Evaluator(actor),Evaluator(learner)
    positions = []
    kinds = {'window','priority','move_destination','move_group','cast_target','trigger_target','legend_choose','combat_target'}
    records = [json.loads(x) for x in (fresh/'records/iter_0491.jsonl').read_text().splitlines()][:4]
    for record in records:
        game = Game(record['seed'],config['provenance']['game_config'])
        options = []
        for index,step in enumerate(record['trace']):
            groups = action_groups(game)
            if game.decision['kind'] in kinds and 2<=len(groups)<=12:
                key = hashlib.sha256(f"noise-probe-v1:{record['seed']}:{index}".encode()).digest()
                options.append((key,index,game.clone()))
            game.step(step['action'])
        positions.extend((record['seed'],i,g) for _,i,g in sorted(options,key=lambda x:x[0])[:5])

    def kl(p,q):
        keep=p>0
        return float(np.sum(p[keep]*(np.log(p[keep])-np.log(np.maximum(q[keep],1e-30)))))

    out = {'scope':'Same20 frozen branching states and8 repeat seeds per condition; actor359, learner490; CPU only.',
        'limitations':['Finite repeated-search variability is not an irreducible noise floor.',
            'Small purposive sample from4 games; increased simulations are not ground truth.',
            'Fixed hidden world is only a diagnostic control and must not be used as an omniscient playing policy.'], 'conditions':{}}
    output = ROOT/'research/policy-noise-controls.json'
    conditions = [('16_noise25',16,.25,False),('16_noise10',16,.1,False),('16_noise0',16,0.,False),
        ('64_noise25',64,.25,False),('64_noise0',64,0.,False),('16_noise0_fixedworld',16,0.,True)]
    for label,sims,noise,fixed in conditions:
        rows = []
        for number,(seed,index,game) in enumerate(positions):
            game = game.clone()
            if fixed:
                game.determinize(game.to_move,8_122_000+number)
            legal = game.legal()
            groups = action_groups(game)
            indices = {a:i for i,a in enumerate(legal)}
            def aggregate(p):
                p=np.asarray([sum(p[indices[a]] for a in group) for group in groups],np.float64)
                return p/p.sum()
            targets=[]
            for repeat in range(8):
                kwargs=dict(simulations=sims,seed=7_311_000+number*101+repeat,selfplay=noise>0,noise_fraction=noise,need_value=False)
                if fixed:
                    with patch.object(type(game),'determinize',lambda self,viewer,seed:None):
                        result=search(game,teacher,**kwargs)
                else:
                    result=search(game,teacher,**kwargs)
                targets.append(aggregate(result.policy))
            targets=np.asarray(targets)
            mean=targets.mean(0)
            prior=aggregate(current(game.encode(game.to_move),legal)[0])
            noise_kl=float(np.mean([kl(p,mean) for p in targets]))
            mismatch=kl(mean,prior)
            top=np.argmax(targets,axis=1)
            modal=max(int((top==i).sum()) for i in set(top))
            rows.append({'seed':seed,'decision':index,'kind':game.decision['kind'],'choices':len(groups),
                'variability':noise_kl,'learner_to_mean_KL':mismatch,'single_target_KL':float(np.mean([kl(p,prior) for p in targets])),
                'greedy_disagreement_from_mode':1-modal/8,'mean_policy':mean.tolist()})
        means={key:float(np.mean([r[key] for r in rows])) for key in ('variability','learner_to_mean_KL','single_target_KL','greedy_disagreement_from_mode')}
        out['conditions'][label]={'simulations':sims,'noise_fraction':noise,'fixed_world':fixed,'means':means,'positions':rows}
        output.write_text(json.dumps(out,indent=2)+'\n')
        print(json.dumps({'condition':label,**means}),flush=True)
    out['status']='complete'
    output.write_text(json.dumps(out,indent=2)+'\n')


if __name__=='__main__':
    main()
