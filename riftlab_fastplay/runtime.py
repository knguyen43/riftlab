"""Process-local fast-search adapters; older run fingerprints stay unchanged."""
from contextlib import contextmanager
import hashlib
from pathlib import Path

from riftlab_selection import runtime as selection


def source_hash():
    h=hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob('*.py')):
        h.update(path.name.encode());h.update(path.read_bytes())
    return h.hexdigest()


def provenance_for(module,game_config,execution=None,base=None,settings=None):
    p=selection.provenance_for(module,game_config,execution,base,settings)
    return {**p,'fastplay':{'version':1,'source_sha256':source_hash(),
        'forced':'single semantic action bypasses MCTS; self-play also bypasses neural inference; exact trace and terminal label retained',
        'runes':'conservative search quotient of interchangeable rune choices; domains, resource effects and referenced rune identities stay distinct',
        'targets':'full engine legal menu retained; equivalent-class search mass projected uniformly over aliases',
        'historical_targets':'verified transferred replay keeps its original source policy targets; new episodes use the projected class policy',
        'rules':'unchanged canonical Game, features, action IDs, legal menus and revelation keys',
        'continuation':'latest learner, Adam, all RNG states, recent replay and reserved validation provenance preserved'}}


@contextmanager
def activated(execution,base,settings):
    import riftbound_zero.network as reference_network
    import riftbound_zero.train as reference
    import riftlab_farm.pool as pool
    import riftlab_farm.train as farm
    from . import network,search
    changes=[]
    with selection.activated(execution,base,settings):
        def replace(obj,key,value):
            changes.append((obj,key,getattr(obj,key)));setattr(obj,key,value)
        try:
            for obj in (pool,farm):
                for key,value in {'provenance_for':provenance_for,'load_checkpoint':network.load_checkpoint,
                        'save_checkpoint':network.save_checkpoint,'Evaluator':network.Evaluator}.items():replace(obj,key,value)
            replace(reference_network,'load_checkpoint',network.load_checkpoint)
            replace(reference_network,'Evaluator',network.Evaluator)
            replace(reference,'search',search.episode_search)
            replace(pool,'episode',search.episode)
            replace(reference,'episode',search.episode)
            yield
        finally:
            for obj,key,value in reversed(changes):setattr(obj,key,value)
