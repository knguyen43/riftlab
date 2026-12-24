"""Actor-local observation encoder. All scratch state belongs to one viewer and one call."""
from collections import defaultdict
import numpy as np

from riftbound_zero.features import encode as legacy_encode
from riftbound_zero.game import Game as Engine, IDENTITIES, NAMES
from riftlab_canonical.encoding import POINTERS, CARD_BASES, action_map, pointer

POINTER_INDEX = np.asarray(POINTERS)
CHAMPION = IDENTITIES.index(NAMES['Irelia, Fervent'])


class FeatureView:
    """Reuse the engine's might calculation with a single gear scan per observation."""
    might = Engine.might

    def __init__(self, game):
        self.game = game
        self.cards = game.cards
        self.relative_id = game.relative_id
        self.card, self.defn, self.name = game.card, game.defn, game.name
        self.combat = game.combat
        self._known_top, self._known_bottom = game._known_top, game._known_bottom
        self.by_target = defaultdict(list)
        for cid in game.gear():
            self.by_target[self.cards[cid]['attached_to']].append(cid)

    def attachments(self, cid):
        return self.by_target.get(cid, ())

    def __getattr__(self, name):
        return getattr(self.game, name)


def raw_features(game, viewer):
    return legacy_encode(FeatureView(game), viewer)


def ranks(keys):
    table = {key: i for i, key in enumerate(sorted(set(keys)))}
    return [table[key] for key in keys]


def encode(game, viewer):
    raw = raw_features(game, viewer)
    cards = raw[:5120].reshape(80, 64)
    g = raw[5120:]
    selected = g[192:272].copy()
    assigned = g[2896:2976]
    roles = defaultdict(list)
    # Only populated graph edges can contribute a role or require remapping.
    offsets = POINTER_INDEX[g[POINTER_INDEX] > 0].tolist()
    for offset in offsets:
        roles[pointer(g[offset])].append(offset)
    legal_roles = defaultdict(list)
    if game.decision and game.to_move == viewer:
        context = game.decision['context']
        for key in ('id', 'unit'):
            cid = context.get(key)
            if type(cid) is int and cid in game.cards:
                selected[game.relative_id(cid, viewer)] = 1
        for action, _, payload in game.decision['options']:
            role = game.decision['kind']
            index = None
            if 600 <= action < 680:
                index = action-600
            elif isinstance(payload, dict) and any(base <= action < base+40 for base in CARD_BASES):
                if payload.get('id') is not None:
                    index = game.relative_id(payload['id'], viewer)
                    role += ':'+str(payload.get('type'))
            if index is not None:
                amount = payload.get('amount', 0) if isinstance(payload, dict) else 0
                legal_roles[index].append((role, amount))
    edges = {i: pointer(cards[i,49]) for i in np.flatnonzero(cards[:,49]>0).tolist()}
    labels = cards.copy()
    labels[:,49] = 0
    static = [(i//40, row.tobytes(), s, a, tuple(roles.get(i, ())), tuple(sorted(legal_roles.get(i, ()))))
              for i, (row, s, a) in enumerate(zip(labels, selected.tolist(), assigned.tolist()))]
    colors = ranks(static)
    if edges:
        incoming = defaultdict(list)
        for source, target in edges.items():
            incoming[target].append(source)
        for _ in range(80):
            keys = [(static[i], colors[i], colors[edges[i]] if i in edges else -1,
                     tuple(sorted(colors[j] for j in incoming.get(i, ())))) for i in range(80)]
            refined = ranks(keys)
            stable = len(set(refined)) == len(set(colors))
            colors = refined
            if stable:
                break
    visible = cards.any(axis=1).tolist()
    order = []
    for start in (0, 40):
        ids = sorted(range(start,start+40),key=lambda i:(not (visible[i] or i in roles),colors[i]))
        champion = np.flatnonzero(cards[start:start+40,CHAMPION]==1)
        if len(champion)==1:
            reserved = start+int(champion[0])
            ids.remove(reserved)
            ids.append(reserved)
        order.extend(ids)
    representative = {}
    for slot, old in enumerate(order):
        representative.setdefault(colors[old],slot)
    mapping = np.asarray([representative[c] for c in colors],dtype=np.int64)
    # raw is private to this call; advanced indexing makes a copy before assignment.
    for source,target in edges.items():
        cards[source,49] = (mapping[target]+1)/80
    cards[:] = cards[order]
    g[192:272] = selected[order]
    g[2896:2976] = assigned[order]
    for offset in offsets:
        g[offset] = (mapping[pointer(g[offset])]+1)/80
    return np.concatenate((raw,action_map(game,viewer,mapping)))


def install():
    from riftlab_canonical import game, encoding
    game.legacy_encode = raw_features
    game.encode = encoding.encode = encode
