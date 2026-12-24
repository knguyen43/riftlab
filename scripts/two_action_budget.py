"""Per-root 16/32 simulation policy. Only the caller chooses where to enable it."""
from collections import Counter
from riftlab_fastplay.choices import action_groups

def search_with_budget(search, game, evaluator, *, adaptive, counts=None, **kwargs):
    budget=kwargs['simulations']
    if budget!=32:
        raise ValueError('Expected a 32-simulation baseline')
    if adaptive and len(action_groups(game))==2:
        budget=16
    result=search(game,evaluator,**{**kwargs,'simulations':budget})
    groups=len(result.groups)
    expected=0 if groups==1 else 16 if adaptive and groups==2 else 32
    if result.simulations!=expected:
        raise ValueError('Actual simulation count differs from root policy')
    if counts is not None:
        counts[result.simulations]+=1
    return result
