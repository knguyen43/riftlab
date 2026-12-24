"""Observe leaf-perspective differences without changing search or enabling root values."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


@contextmanager
def observe_leaves(model, root_viewer, rows, *, redraw_checks=2):
    import numpy as np
    import torch
    from riftlab_fastplay.search import core_mcts,features_of
    original=core_mcts.simulate
    checked=0
    def simulate(*args,**kwargs):
        nonlocal checked
        result=original(*args,**kwargs)
        if result is None:return result
        node,leaf,path=result
        if leaf.over or node.player not in (0,1):return result
        def value(viewer):
            x=features_of(leaf,viewer)
            with torch.no_grad():
                _,logits,_=model(torch.from_numpy(x.copy()).unsqueeze(0),torch.tensor([2]))
            return x,torch.softmax(logits,1)[0].numpy()
        mover_x,mover=value(node.player);root_x,root=value(root_viewer)
        if not np.isfinite(root).all() or not np.isfinite(mover).all():raise ValueError('Non-finite critic output')
        mover_root=float(mover[0] if node.player==root_viewer else mover[1])
        item={'mover':node.player,'root_viewer':root_viewer,'mover_root_win':mover_root,
              'observer_root_win':float(root[0]),'signed_gap':float(root[0])-mover_root,
              'same_view':node.player==root_viewer}
        if item['same_view'] and not np.allclose(root,mover,rtol=0,atol=1e-7):raise ValueError('Same-view values differ')
        if not item['same_view'] and checked<redraw_checks:
            world=leaf.clone();world.determinize(root_viewer,832771+checked)
            equivalent=features_of(world,root_viewer)
            # The critic consumes the first8192 features. The trailing action
            # map belongs to policy, which is never read from an observer row.
            item['hidden_redraw_equal']=bool(np.array_equal(root_x[:8192],equivalent[:8192]))
            item['observer_action_map_equal']=bool(np.array_equal(root_x[8192:],equivalent[8192:]))
            checked+=1
        rows.append(item)
        return result
    core_mcts.simulate=simulate
    try:yield
    finally:core_mcts.simulate=original


def main():
    import numpy as np
    import torch
    from scripts.farm_io import atomic_json
    from scripts.elo_ladder import file_sha
    from scripts.checkpoint_io import load_checkpoint
    from scripts.learner_training import verify_profile
    from riftlab_canonical.game import Game
    from riftlab_fastplay.network import Evaluator
    from riftlab_fastplay.search import search
    from riftlab_fastplay.choices import action_groups
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,required=True);parser.add_argument('--iteration',type=int,required=True)
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--roots',type=int,default=32)
    args=parser.parse_args();run=args.run.resolve();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    if (out/'summary.json').exists() and json.loads((out/'summary.json').read_text()).get('status')=='complete':return
    config=json.loads((run/'config.json').read_text());verify_profile(config);torch.set_num_threads(1)
    checkpoint=run/f'models/iter_{args.iteration:04d}.pt';sha=file_sha(checkpoint)
    model,_=load_checkpoint(checkpoint,provenance=config['provenance']);evaluator=Evaluator(model)
    bank=json.loads((run/f'validation/before_iter_{args.iteration:04d}.json').read_text())
    plan={'checkpoint':str(checkpoint),'sha256':sha,'source_sha256':file_sha(__file__),'roots':args.roots,
          'simulations':32,'root_noise':False,'root_values_enabled':False,'observer_training_enabled':False}
    atomic_json(out/'plan.json',plan);observations=[];roots=[]
    for item in bank['games']:
        record=json.loads((run/'validation'/item['record']).read_text())
        game=Game(seed=record['seed'],config=config['provenance']['game_config'])
        wanted=set(np.linspace(0,len(record['trace'])-1,4,dtype=int).tolist())
        for i,step in enumerate(record['trace']):
            if len(roots)<args.roots and i in wanted and len(action_groups(game))>1:
                local=[]
                with observe_leaves(model,game.to_move,local):result=search(game,evaluator,simulations=32,seed=713000+len(roots))
                roots.append({'seed':record['seed'],'decision':i,'viewer':game.to_move,'leaves':len(local),
                              'selected_action':result.choose(np.random.default_rng(1),0.)})
                observations.extend(local)
            if game.to_move!=step['player'] or step['action'] not in game.legal():raise ValueError('Invalid root replay')
            if list(game.step(step['action']))!=step['chance']:raise ValueError('Root replay revelations differ')
        if len(roots)>=args.roots:break
    if file_sha(checkpoint)!=sha:raise ValueError('Frozen checkpoint changed')
    other=[x for x in observations if not x['same_view']];checks=[x['hidden_redraw_equal'] for x in other if 'hidden_redraw_equal' in x]
    report={'status':'complete','plan':plan,'roots':roots,'leaves':observations,
            'summary':{'roots':len(roots),'other_player_leaves':len(other),
              'mean_absolute_view_gap':float(np.mean([abs(x['signed_gap']) for x in other])) if other else None,
              'hidden_redraw_checks':len(checks),'hidden_redraw_mismatches':sum(not x for x in checks)},
            'limits':['Observer inputs may be outside the critic training distribution; a gap does not prove which estimate is correct.',
                      'No root-view values were used in search backup or policy priors; no playing-strength claim.',
                      'Redraw checks are sampled encoding-equivalence diagnostics, not a full hidden-information proof.',
                      'Root-view search requires separately versioned observer training and a frozen strength comparison before adoption.']}
    atomic_json(out/'summary.json',report)


if __name__=='__main__':main()
