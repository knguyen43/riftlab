"""Exact legacy parameter transfer; canonical input and equivariant logits."""
from pathlib import Path
import numpy as np
import torch

from riftbound_zero.network import make_network as legacy_make,load_checkpoint as legacy_load
from riftbound_zero.network import save_checkpoint,_finite_state,Evaluator as LegacyEvaluator,FORMAT,FORMAT_VERSION
from riftbound_zero.search import CORE_PIN
from .encoding import NUM_FEATURES,NUM_ACTIONS,STATE_FEATURES


class Remap(torch.autograd.Function):
    @staticmethod
    def forward(ctx,logits,indices):
        ctx.save_for_backward(indices.detach().cpu());ctx.device=logits.device;ctx.width=logits.shape[1]
        return torch.gather(logits,1,indices)

    @staticmethod
    def backward(ctx,gradient):
        # DirectML gather backward overwrites repeated indices rather than
        # adding them. Duplicate equivalent actions MUST accumulate gradients.
        indices,=ctx.saved_tensors
        result=torch.zeros((gradient.shape[0],ctx.width),dtype=gradient.dtype)
        result.scatter_add_(1,indices,gradient.detach().cpu())
        return result.to(ctx.device),None


class CanonicalNet(torch.nn.Module):
    def __init__(self,core):
        super().__init__();self.core=core
        self.config={'kind':'canonical-card-graph-v1','features':NUM_FEATURES,'actions':NUM_ACTIONS,'seats':2,
                     'game':'irelia-canonical-v1','hidden':core.config['hidden'],'blocks':core.config['blocks'],'core':dict(core.config)}

    def forward(self,x,n_players):
        logits,value,margin=self.core(x[:,:STATE_FEATURES],n_players)
        indices=x[:,STATE_FEATURES:].clamp(min=0).long()
        return Remap.apply(logits,indices),value,margin


def make_network(*,hidden=64,blocks=2,seed=1):return CanonicalNet(legacy_make(hidden=hidden,blocks=blocks,seed=seed)).eval()


def load_checkpoint(path,*,provenance=None):
    payload=torch.load(Path(path),map_location='cpu',weights_only=True)
    if payload.get('architecture',{}).get('kind')!='canonical-card-graph-v1':return legacy_load(path,provenance=provenance)
    if payload.get('format')!=FORMAT or payload.get('version')!=FORMAT_VERSION or payload.get('core_revision')!=CORE_PIN:
        raise ValueError('Unsupported canonical checkpoint')
    if provenance is not None and payload['provenance']!=provenance:raise ValueError('Canonical checkpoint provenance differs')
    arch=payload['architecture'];model=make_network(hidden=arch['hidden'],blocks=arch['blocks'])
    if model.config!=arch:raise ValueError('Canonical architecture differs')
    model.load_state_dict(payload['state_dict'],strict=True);_finite_state(model.state_dict())
    return model.eval(),payload


class CanonicalEvaluator:
    representation='canonical-card-graph-v1'
    def __init__(self,model):self.model=model
    def __call__(self,features,legal,players=2):
        x=np.asarray(features,np.float32)
        if x.shape!=(NUM_FEATURES,) or not np.isfinite(x).all() or players!=2:raise ValueError('Invalid canonical observation')
        if len(set(legal))!=len(legal) or any(not 0<=a<NUM_ACTIONS or x[STATE_FEATURES+a]<0 for a in legal):raise ValueError('Invalid canonical legal map')
        with torch.no_grad():
            p,v,m=self.model(torch.from_numpy(x.copy()).unsqueeze(0),torch.tensor([2]))
            return torch.softmax(p[0,list(legal)],0).numpy(),torch.softmax(v[0],0).numpy(),m[0].numpy()


def Evaluator(model):return CanonicalEvaluator(model) if isinstance(model,CanonicalNet) else LegacyEvaluator(model)
