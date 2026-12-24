"""Canonicalize observable card graphs; keep engine IDs only in a policy map.

The first 8192 floats are a card-ID-invariant observation. The final 2048
floats map actual action IDs to canonical output logits. Equivalent duplicate
cards share a logit, so no arbitrary tie between duplicate objects leaks into
their policy probabilities. All colors use the already-masked legacy row.
"""
from collections import defaultdict
import numpy as np

from riftbound_zero.features import encode as legacy_encode

STATE_FEATURES=8192
NUM_ACTIONS=2048
NUM_FEATURES=STATE_FEATURES+NUM_ACTIONS
CARD_BASES=(100,160,220,280,340,400)
POINTERS=tuple(start+offset for start in (128,*range(320,2368,64),*range(2368,2880,64)) for offset in (54,56,57))


def pointer(value):
    return int(round(float(value)*80))-1 if value>0 else None


def canonical_state(game,viewer):
    raw=legacy_encode(game,viewer);cards=raw[:5120].reshape(80,64);g=raw[5120:]
    work=cards.copy();work[:,49]=0
    selected=g[192:272].copy();assigned=g[2896:2976]
    # These prompts refer to a card without an announced chain item.
    if game.decision and game.to_move==viewer:
        context=game.decision['context']
        for key in ('id','unit'):
            cid=context.get(key)
            if type(cid) is int and cid in game.cards:
                selected[game.relative_id(cid,viewer)]=1
    roles=[[] for _ in range(80)]
    for offset in POINTERS:
        target=pointer(g[offset])
        if target is not None:roles[target].append(offset)
    attached=[pointer(v) for v in cards[:,49]];incoming=[[] for _ in range(80)]
    for source,target in enumerate(attached):
        if target is not None:incoming[target].append(source)
    # Only the decider may use the contents of its legal menu. An observer
    # must not learn an opponent's private hand from possible actions.
    legal_roles=[[] for _ in range(80)]
    if game.decision and game.to_move==viewer:
        for action,_,payload in game.decision['options']:
            cid=None;role=game.decision['kind']
            if 600<=action<680:cid=next((k for k in game.cards if game.relative_id(k,viewer)==action-600),None)
            elif any(base<=action<base+40 for base in CARD_BASES) and isinstance(payload,dict):
                cid=payload.get('id');role+=':'+str(payload.get('type'))
            if cid is not None:
                extra=payload.get('amount',0) if isinstance(payload,dict) else 0
                legal_roles[game.relative_id(cid,viewer)].append((role,extra))
    static=[(i//40,work[i].tobytes(),float(selected[i]),float(assigned[i]),tuple(roles[i]),tuple(sorted(legal_roles[i]))) for i in range(80)]
    def ranks(keys):
        table={key:i for i,key in enumerate(sorted(set(keys)))}
        return [table[key] for key in keys]
    colors=ranks(static)
    # Color refinement on attachments includes incoming edges: one gear on
    # each of two units differs from two gears on one otherwise identical unit.
    for _ in range(80):
        signatures=[(static[i],colors[i],colors[attached[i]] if attached[i] is not None else -1,
                     tuple(sorted(colors[j] for j in incoming[i]))) for i in range(80)]
        refined=ranks(signatures)
        stable=len(set(refined))==len(set(colors));colors=refined
        if stable:break
    order=[];representative={};classes=defaultdict(list)
    for i,color in enumerate(colors):classes[color].append(i)
    from riftbound_zero.game import IDENTITIES,NAMES
    fervent=IDENTITIES.index(NAMES['Irelia, Fervent'])
    for owner in (0,1):
        ids=list(range(owner*40,owner*40+40))
        visible_champion=[i for i in ids if cards[i,fervent]==1]
        reserved=visible_champion[0] if len(visible_champion)==1 else None
        ids.sort(key=lambda i:(not bool(np.any(cards[i]) or roles[i]),colors[i]))
        if reserved is not None:ids.remove(reserved);ids.append(reserved)
        order.extend(ids)
    for canonical,old in enumerate(order):representative.setdefault(colors[old],canonical)
    mapping=np.asarray([representative[color] for color in colors],dtype=np.int64)
    out=raw.copy();result=out[:5120].reshape(80,64)
    result[:]=cards[order]
    for canonical,old in enumerate(order):
        target=attached[old]
        result[canonical,49]=(mapping[target]+1)/80 if target is not None else 0
    dst=out[5120:];dst[192:272]=selected[order];dst[2896:2976]=assigned[order]
    for offset in POINTERS:
        target=pointer(g[offset]);dst[offset]=(mapping[target]+1)/80 if target is not None else 0
    return out,mapping


def action_map(game,viewer,mapping):
    result=np.full(NUM_ACTIONS,-1,dtype=np.float32)
    if game.over or game.to_move!=viewer:return result
    kind=game.decision['kind'];options=game.decision['options']
    hand_groups=defaultdict(list)
    if kind=='mulligan':
        for cid in game.hand(viewer):hand_groups[int(mapping[game.relative_id(cid,viewer)])].append(cid)
        cursor=0;hand_bits={}
        for group,cids in sorted(hand_groups.items()):
            hand_bits[group]=list(range(cursor,cursor+len(cids)));cursor+=len(cids)
    trigger_descriptors={}
    if kind=='trigger_order':
        for action,_,index in options:
            item=game.pending[index]
            def ref(cid):return int(mapping[game.relative_id(cid,viewer)]) if cid is not None else -1
            trigger_descriptors[action]=(item['name'],item['controller']==viewer,ref(item['source']),tuple(ref(cid) for cid in item['targets']),item['base_energy'],item['base_power'])
        ids={desc:1300+i for i,desc in enumerate(sorted(set(trigger_descriptors.values())))}
    for action,_,payload in options:
        canonical=action
        if kind=='mulligan':
            counts=defaultdict(int)
            for cid in payload:counts[int(mapping[game.relative_id(cid,viewer)])]+=1
            mask=0
            for group,count in counts.items():
                for bit in hand_bits[group][:count]:mask|=1<<bit
            canonical=16+mask
        elif 600<=action<680:canonical=600+int(mapping[action-600])
        elif kind in ('window','priority','payment'):
            for base in CARD_BASES:
                if base<=action<base+40:
                    relative=action-base
                    canonical=base+int(mapping[relative])%40;break
        elif kind=='trigger_order':canonical=ids[trigger_descriptors[action]]
        if not 0<=canonical<NUM_ACTIONS:raise ValueError('Canonical action outside vocabulary')
        result[action]=canonical
    return result


def encode(game,viewer):
    state,mapping=canonical_state(game,viewer)
    return np.concatenate((state,action_map(game,viewer,mapping))).astype(np.float32,copy=False)
