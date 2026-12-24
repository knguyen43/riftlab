"""Checkpoint-compatible canonical weights with explicit fast-search dispatch."""
from riftlab_canonical.network import load_checkpoint as canonical_load
from riftlab_canonical.network import Evaluator as canonical_evaluator,CanonicalEvaluator,save_checkpoint


class FastEvaluator(CanonicalEvaluator):
    representation='canonical-fastplay-v1'


def load_checkpoint(path,*,provenance=None):
    model,payload=canonical_load(path,provenance=provenance)
    if 'fastplay' in payload.get('provenance',{}):model._riftlab_fastplay=True
    return model,payload


def Evaluator(model):
    return FastEvaluator(model) if getattr(model,'_riftlab_fastplay',False) else canonical_evaluator(model)
