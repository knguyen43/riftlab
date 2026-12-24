"""Avoid forced-root search and search once per interchangeable rune choice.

Rules, observations and training-row legal masks remain physical and complete.
The search tree uses representatives; its policy target distributes each
class's mass uniformly across that class's physical actions. A selected alias
maps back to the class representative. No forced outcome is fabricated.
"""
from contextvars import ContextVar
from dataclasses import dataclass
import math
import random
import time

import numpy as np

from riftbound_zero.train import episode as _original_episode
from riftlab_canonical import search as canonical
from .choices import action_groups

SearchDeadline=canonical.SearchDeadline
CORE_PIN=canonical.CORE_PIN
verify_core_pin=canonical.verify_core_pin
features_of=canonical.features_of
legal_of=canonical.legal_of
core_mcts=canonical.core_mcts
_active_stats=ContextVar('riftlab_fastplay_episode_stats',default=None)


def _partition(game):
    full=tuple(legal_of(game));groups=tuple(tuple(g) for g in action_groups(game))
    flat=[a for group in groups for a in group]
    if any(not group for group in groups) or len(flat)!=len(full) or set(flat)!=set(full) or len(set(flat))!=len(flat):
        raise ValueError('Fast-search classes do not partition the complete legal menu')
    order={a:i for i,a in enumerate(full)}
    first=[order[group[0]] for group in groups]
    if first!=sorted(first) or any(order[group[0]]!=min(order[a] for a in group) for group in groups):
        raise ValueError('Fast-search representatives changed engine order')
    return full,groups


class _ReducedHorizon(canonical._Horizon):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs);self._partition_cache=None

    def clone(self):
        return _ReducedHorizon(self.game.clone(),self.max_steps,self.deadline)

    def partition(self):
        if self._partition_cache is None:self._partition_cache=_partition(self.game)
        return self._partition_cache

    def legal(self):return [g[0] for g in self.partition()[1]]

    def step(self,action):
        self._partition_cache=None
        return super().step(action)


@dataclass(frozen=True)
class SearchResult:
    actions:tuple[int,...]
    policy:np.ndarray
    visits:np.ndarray
    win:tuple[float,float]|None
    simulations:int
    elapsed_seconds:float
    priors:np.ndarray
    groups:tuple[tuple[int,...],...]
    class_policy:np.ndarray
    class_visits:np.ndarray
    class_priors:np.ndarray
    stats:dict

    def choose(self,rng,temperature=0.):
        if temperature<0 or not math.isfinite(temperature):raise ValueError('temperature must be finite and nonnegative')
        if len(self.actions)==len(self.groups):
            return canonical.SearchResult.choose(self,rng,temperature)
        if temperature==0:
            i=max(range(len(self.groups)),key=lambda j:(self.class_visits[j],self.class_priors[j]))
            return self.groups[i][0]
        weights=self.class_policy.astype(np.float64);positive=weights>0
        logits=np.full(weights.shape,-np.inf);logits[positive]=np.log(weights[positive])/temperature
        weights=np.exp(logits-np.max(logits));weights/=weights.sum()
        # Sampling the full vocabulary preserves singleton-path RNG usage;
        # class probabilities stay correct even at temperatures other than1.
        full=np.zeros(len(self.actions),np.float64);indices={a:i for i,a in enumerate(self.actions)};representatives={}
        for group,weight in zip(self.groups,weights):
            for action in group:full[indices[action]]=weight/len(group);representatives[action]=group[0]
        full/=full.sum()
        selected=self.actions[int(rng.choice(len(self.actions),p=full))]
        return representatives[selected]


def _evaluate(game,evaluator,player,full):
    p,v,m=(np.asarray(a,dtype=np.float64) for a in evaluator(features_of(game,player),list(full),2))
    if p.shape!=(len(full),) or v.shape!=(2,) or m.shape!=(2,):raise ValueError('Evaluator returned incompatible fast-search shapes')
    if not all(np.isfinite(a).all() for a in (p,v,m)) or (p<0).any() or (v<0).any() or abs(v.sum()-1)>1e-5:
        raise ValueError('Evaluator returned invalid fast-search probabilities')
    if len(p) and p.sum()<=0:raise ValueError('Fast-search priors have no mass')
    return p,v,m


def _check_cancel(evaluator):
    import riftlab_farm.pool as farm_pool
    for stop in (getattr(evaluator,'stop',None),farm_pool._STOP):
        if stop is not None and stop.is_set():raise SearchDeadline('Self-play worker stopped by coordinator')


def _result(actions,groups,policy,visits,priors,full_priors,win,simulations,started,evaluations,requested):
    indices={a:i for i,a in enumerate(actions)};projected=np.zeros(len(actions),np.float32);counts=np.zeros(len(actions),np.int64)
    for group,mass,count in zip(groups,policy,visits):
        for action in group:projected[indices[action]]=mass/len(group)
        counts[indices[group[0]]]=count
    stats={'roots':1,'forced_roots':int(len(groups)==1),'raw_forced_roots':int(len(actions)==1),
        'rune_alias_forced_roots':int(len(actions)>1 and len(groups)==1),'root_alias_actions_removed':len(actions)-len(groups),
        'requested_simulations':requested,'performed_simulations':simulations,'neural_evaluations':evaluations}
    active=_active_stats.get()
    if active is not None:
        for key,value in stats.items():active[key]=active.get(key,0)+value
    return SearchResult(actions,projected,counts,win,simulations,time.monotonic()-started,np.asarray(full_priors,np.float64),
        groups,np.asarray(policy,np.float32),np.asarray(visits,np.int64),np.asarray(priors,np.float64),stats)


def search(game,evaluator,*,simulations=32,seed=1,c_puct=1.5,selfplay=False,dirichlet_alpha=.3,
           noise_fraction=.25,deadline=None,max_search_steps=1024,need_value=True):
    if game.over:raise ValueError('Cannot search a terminal state')
    if not isinstance(simulations,int) or isinstance(simulations,bool) or simulations<1:raise ValueError('simulations must be a positive integer')
    if c_puct<=0 or not math.isfinite(c_puct) or max_search_steps<1:raise ValueError('Invalid fast-search budget')
    if dirichlet_alpha<=0 or not math.isfinite(dirichlet_alpha) or not 0<=noise_fraction<=1:raise ValueError('Invalid root-noise settings')
    _check_cancel(evaluator)
    if deadline is not None and time.monotonic()>=deadline:raise SearchDeadline('Search wall-clock budget expired')
    started=time.monotonic();actions,groups=_partition(game);viewer=game.to_move
    if viewer not in (0,1) or not groups:raise ValueError('Invalid fast-search root')
    if deadline is not None and time.monotonic()>=deadline:raise SearchDeadline('Search wall-clock budget expired')
    if len(groups)==1:
        full_priors=np.full(len(actions),1/len(actions));win=None;evaluations=0
        if need_value:
            full_priors,value,_=_evaluate(game,evaluator,viewer,actions);full_priors/=full_priors.sum()
            absolute=[0.,0.];absolute[viewer]=float(value[0]);absolute[1-viewer]=float(value[1]);win=tuple(absolute);evaluations=1
        return _result(actions,groups,[1.],[0],[1.],full_priors,win,0,started,evaluations,simulations)
    if len(groups)==len(actions):
        # Leave ordinary branching positions on the original adapter. The
        # quotient's reference scan is only worth repeating inside the tree
        # when the real root itself has interchangeable rune actions.
        calls=0
        def measured(*args):
            nonlocal calls
            calls+=1
            return evaluator(*args)
        result=canonical.search(game,measured,simulations=simulations,seed=seed,c_puct=c_puct,selfplay=selfplay,
            dirichlet_alpha=dirichlet_alpha,noise_fraction=noise_fraction,deadline=deadline,max_search_steps=max_search_steps)
        return _result(actions,groups,result.policy,result.visits,result.priors,result.priors,result.win,
            result.simulations,started,calls,simulations)
    rng,noise_rng=random.Random(int(seed)),np.random.default_rng(int(seed))
    tree=core_mcts.Tree(_ReducedHorizon(game,max_search_steps,deadline),redet=True,rng=rng)
    root_expanded=False;evaluations=0;root_full_priors=None
    for _ in range(simulations):
        if deadline is not None and time.monotonic()>=deadline:raise SearchDeadline('Search wall-clock budget expired')
        request=core_mcts.simulate(tree,rng,c_puct,chance_k=0,margin_w=0.)
        if request is None:continue
        node,leaf,path=request
        if node.acts:
            full,classes=leaf.partition()
            if [g[0] for g in classes]!=node.acts:raise ValueError('Determinization changed fast-search classes')
        else:full,classes=(),()
        fullp,value,margin=_evaluate(leaf,evaluator,node.player,full);evaluations+=1
        indices={a:i for i,a in enumerate(full)}
        priors=np.asarray([sum(fullp[indices[a]] for a in group) for group in classes],np.float64)
        if len(priors):priors/=priors.sum()
        core_mcts.expand_and_backup(node,path,priors.tolist(),value.tolist(),margin.tolist(),2,tree=tree)
        if node is tree.root and not root_expanded:
            root_full_priors=fullp/fullp.sum();root_expanded=True
            if selfplay:core_mcts.add_noise(node,dirichlet_alpha,noise_fraction,noise_rng)
    policy=np.asarray(core_mcts.visits_target(tree.root),np.float32)
    win=core_mcts.root_win(tree.root)
    if win is None:win=tree.root.vec
    return _result(actions,groups,policy,tree.root.Nv,tree.root.P0,root_full_priors,
        (float(win[0]),float(win[1])),simulations,started,evaluations,simulations)


def episode_search(game,evaluator,**kwargs):
    """The episode consumes action/policy, never a forced-root value estimate."""
    kwargs['need_value']=False
    return search(game,evaluator,**kwargs)


def episode(*args,**kwargs):
    stats={};token=_active_stats.set(stats)
    try:result=_original_episode(*args,**kwargs)
    finally:_active_stats.reset(token)
    result['fastplay']=stats
    return result
