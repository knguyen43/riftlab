"""Conservative equivalence classes for physical copies of board runes.

The full engine action list stays intact. A search caller may search one
representative per returned class, then expand its result to physical actions.
This does not identify passing, floating resources, or different domains as
the same move. Previously selected rune objects always remain distinct.
"""
from collections import Counter
import math

from riftbound_zero.game import EXHAUST_RUNE,RECYCLE_RUNE,MISC

_SCALARS=(type(None),bool,int,float,str,bytes)
_NO_KEY=object()


def _freeze(value,active=None):
    """Preserve the entire rune value, refusing unknown or cyclic metadata."""
    kind=type(value)
    if kind in _SCALARS:
        if kind is float:
            if not math.isfinite(value):return _NO_KEY
            return ('float',value.hex())
        return (kind.__name__,value)
    if kind not in (dict,list,tuple,set,frozenset):return _NO_KEY
    active=set() if active is None else active
    oid=id(value)
    if oid in active:return _NO_KEY
    active.add(oid)
    try:
        if kind is dict:
            parts=[]
            for key,item in value.items():
                a,b=_freeze(key,active),_freeze(item,active)
                if a is _NO_KEY or b is _NO_KEY:return _NO_KEY
                parts.append((a,b))
            return ('dict',tuple(sorted(parts)))
        parts=[_freeze(item,active) for item in value]
        if any(item is _NO_KEY for item in parts):return _NO_KEY
        if kind in (set,frozenset):parts.sort()
        return (kind.__name__,tuple(parts))
    finally:
        active.remove(oid)


def _externally_referenced(game,rune_ids):
    """Find board-rune identities reachable outside the board's own field.

Scanning offered actions is harmless for the supported kinds: their payloads
contain indices, never rune objects. Rune-target prompts are not optimized.
Unknown opaque state is treated conservatively by protecting every rune.
"""
    pending=[];seen={id(game),id(game.__dict__)};protected=set()
    def add(value):
        if type(value) not in _SCALARS:pending.append(value)
    for name,value in game.__dict__.items():
        if name!='runes':add(value)
    while pending:
        value=pending.pop();oid=id(value)
        if oid in rune_ids:
            protected.add(oid)
            if protected==rune_ids:return protected
            continue
        if oid in seen:continue
        seen.add(oid);kind=type(value);understood=False
        if isinstance(value,dict):
            for key,item in value.items():add(key);add(item)
            understood=kind is dict
        elif isinstance(value,(list,tuple,set,frozenset)):
            for item in value:add(item)
            understood=kind in (list,tuple,set,frozenset)
        if understood:continue
        namespace=getattr(value,'__dict__',None)
        if isinstance(namespace,dict):add(namespace);understood=True
        # Slot-backed custom state can also contain an already-chosen rune.
        for cls in kind.__mro__:
            slots=cls.__dict__.get('__slots__',())
            slots=(slots,) if isinstance(slots,str) else slots
            for name in slots:
                if name in ('__dict__','__weakref__'):continue
                if name.startswith('__') and not name.endswith('__'):
                    name='_'+cls.__name__.lstrip('_')+name
                try:add(getattr(value,name))
                except AttributeError:pass
                understood=True
        if not understood:
            # Numeric arrays and other opaque future state are uncommon here.
            # Disabling a shortcut is preferable to missing an identity edge.
            return set(rune_ids)
    return protected


def action_groups(game):
    """Partition ``game.legal()`` in order; first member is the representative.

    Only equal-state same-owner rune-copy choices merge. Every other engine
    action remains its own group. The function never mutates the game.
    """
    legal=tuple(game.legal())
    singles=tuple((action,) for action in legal)
    if len(legal)<2:return singles
    decision=getattr(game,'decision',None)
    if not isinstance(decision,dict) or decision.get('kind') not in ('window','priority','payment','ready_runes'):
        return singles
    owner=decision.get('player')
    board=getattr(game,'runes',None)
    if type(owner) is not int or owner not in (0,1) or not isinstance(board,(list,tuple)) or len(board)!=2:
        return singles
    if any(not isinstance(runes,(list,tuple)) for runes in board):return singles
    options={action:payload for action,_,payload in decision['options']}
    candidates={};states={}
    for action in legal:
        payload=options.get(action);operation=index=None
        if decision['kind']=='ready_runes':
            if type(payload) is int and action==MISC+payload:
                operation,index='ready',payload
        elif type(payload) is dict and set(payload)=={'type','index'}:
            index=payload['index'];operation=payload['type']
            if type(index) is not int or type(operation) is not str:continue
            base={'rune_energy':EXHAUST_RUNE,'rune_power':RECYCLE_RUNE}.get(operation)
            if type(index) is not int or base is None or action!=base+index:
                operation=index=None
        if operation is None or index is None or not 0<=index<len(board[owner]):continue
        rune=board[owner][index]
        if type(rune) is not dict or rune.get('domain') not in ('calm','chaos') or type(rune.get('exhausted')) is not bool:continue
        if operation=='rune_energy' and rune['exhausted']:continue
        if operation=='ready' and not rune['exhausted']:continue
        oid=id(rune)
        if oid not in states:states[oid]=_freeze(rune)
        if states[oid] is not _NO_KEY:candidates[action]=(operation,owner,states[oid],oid)
    counts=Counter(value[:3] for value in candidates.values())
    # Most target/movement and already-distinct resource menus need no scan.
    if not any(count>1 for count in counts.values()):return singles
    rune_counts=Counter(id(rune) for runes in board for rune in runes)
    protected={oid for oid,count in rune_counts.items() if count>1}
    protected.update(_externally_referenced(game,set(rune_counts)))
    groups=[];positions={}
    for action in legal:
        candidate=candidates.get(action)
        if candidate is None or candidate[3] in protected or counts[candidate[:3]]<2:
            groups.append([action]);continue
        key=candidate[:3]
        if key not in positions:positions[key]=len(groups);groups.append([])
        groups[positions[key]].append(action)
    return tuple(tuple(group) for group in groups)
