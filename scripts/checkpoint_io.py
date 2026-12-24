"""Checkpoint/evaluator/search dispatch without changing legacy source hashes."""
from riftlab_fastplay.network import load_checkpoint,Evaluator,FastEvaluator
from riftlab_canonical.network import CanonicalEvaluator
from riftbound_zero.search import search as legacy_search


def search(game,evaluator,**kwargs):
    if isinstance(evaluator,FastEvaluator) or getattr(evaluator,'representation',None)=='canonical-fastplay-v1':
        from riftlab_fastplay.search import search as fast_search
        return fast_search(game,evaluator,**kwargs)
    if isinstance(evaluator,CanonicalEvaluator) or getattr(evaluator,'representation',None)=='canonical-card-graph-v1':
        from riftlab_canonical.search import search as canonical_search
        return canonical_search(game,evaluator,**kwargs)
    return legacy_search(game,evaluator,**kwargs)
