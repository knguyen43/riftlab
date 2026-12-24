"""Routine champion screens and bounded confirmation, with unchanged thresholds."""
from scripts.elo_ladder import now


def champion_iterations(run,candidate_iteration):
    from riftlab_stable.champion import read_champion
    champion=read_champion(run)
    if not champion:raise ValueError('Champion-only evaluation requires a retained champion')
    return [champion['iteration']] if champion['iteration']!=candidate_iteration else []


def confirmation_request(ladder,plan,*,enabled,screen_pairs=32):
    """An early screen can stop for futility; promotion still needs the full test."""
    if not enabled or plan.get('purpose')=='promotion_confirmation':return None
    from riftlab_stable.champion import read_champion,paired_evidence
    champion=read_champion(ladder.run)
    if not champion:return None
    candidate=plan['candidate'];incumbent=f"iter_{champion['iteration']:04d}"
    if candidate==incumbent:return None
    import json
    settings=json.loads((ladder.run/'config.json').read_text())['provenance']['stability']['settings']
    evidence=paired_evidence(ladder.state['matches'],candidate,incumbent)
    required=(settings['promotion_games']+1)//2
    if evidence['pairs']<screen_pairs or evidence['pairs']>=required or evidence['score']<settings['promotion_score']:return None
    return {'candidate':ladder.state['models'][candidate],
        'opponent':ladder.state['models'][incumbent],
        'pairs':required-evidence['pairs'],'screen_evidence':evidence,
        'rule':{'screen_minimum_pairs':screen_pairs,'screen_minimum_score':settings['promotion_score'],
            'promotion_minimum_games':settings['promotion_games'],'promotion_maximum_one_sided_p':settings['promotion_p']}}


def maybe_promote(run,settings,*,simulations):
    """Use the existing promotion rule in the explicitly configured search pool."""
    import hashlib
    import json
    from pathlib import Path
    from riftlab_stable.champion import initialize,paired_evidence,publish
    run=Path(run);champion=initialize(run);active=run/'elo/active.json'
    if not active.exists():return champion
    pool=json.loads(active.read_text())['pool']
    if not pool.startswith(f'sims-{simulations}-') or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-' for c in pool):
        raise ValueError('Promotion requires the configured evaluation search pool')
    state=json.loads((run/'elo'/pool/'state.json').read_text());config=json.loads((run/'config.json').read_text())
    if state['protocol']['simulations']!=simulations or config['training']['evaluate_simulations']!=simulations:
        raise ValueError('Promotion simulation budget differs from the saved configuration')
    if state['protocol']['provenance']!={k:v for k,v in config['provenance'].items() if k!='farm'}:
        raise ValueError('Promotion evidence uses another engine/runtime')
    incumbent=f"iter_{champion['iteration']:04d}";eligible=[]
    for name,info in state['models'].items():
        if name==incumbent:continue
        evidence=paired_evidence(state['matches'],name,incumbent)
        if (evidence['games']>=settings.promotion_games and evidence['score']>=settings.promotion_score
                and evidence['one_sided_p']<=settings.promotion_p):
            eligible.append((evidence['score'],info['iteration'],info,evidence))
    if eligible:
        _,iteration,info,evidence=max(eligible,key=lambda row:(row[0],-row[1]))
        if hashlib.sha256((run/f'models/iter_{iteration:04d}.pt').read_bytes()).hexdigest()!=info['sha256']:
            raise ValueError('Promotion checkpoint changed')
        champion=publish(run,iteration,{'kind':'fresh paired head-to-head','against':incumbent,'pool':pool,
            'simulations':simulations,**evidence,'rule':{'minimum_games':settings.promotion_games,
                'minimum_score':settings.promotion_score,'maximum_one_sided_p':settings.promotion_p},
            'note':'Unchanged conservative promotion thresholds; screen alone cannot promote.'})
    return champion
