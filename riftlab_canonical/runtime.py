"""Versioned process-local adapters; every old run keeps its original sources."""
from contextlib import contextmanager
import hashlib
from pathlib import Path

from riftlab_adaptive import runtime as adaptive
from riftbound_zero import game as legacy_game


def source_hash():
    h=hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob('*.py')):
        h.update(path.name.encode());h.update(path.read_bytes())
    return h.hexdigest()


def provenance_for(module,game_config,execution=None,base=None,settings=None):
    from .encoding import NUM_FEATURES
    p=adaptive.provenance_for(legacy_game,game_config,execution,base,settings)
    return {**p,'engine_module':'riftlab_canonical.game','engine_version':legacy_game.ENGINE_VERSION+'-canonical-1',
        'feature_layout':{'revision':5,'features':NUM_FEATURES,'actions':2048},
        'canonical':{'version':1,'source_sha256':source_hash(),'state_features':8192,'action_map_features':2048,
        'representation':'observable card-graph colors; canonical card ordering and references; equivalent actions share a logit',
        'search':'pinned PUCT; greedy argmax (visits, original prior), matching zero-core select_index',
        'transfer':'legacy core parameters copied exactly; changed representation and decision rule; fresh optimizer/replay',
        'gradient':'duplicate canonical-action gradients accumulated on CPU before neural backprop on the selected device'}}


@contextmanager
def activated(execution,base,settings):
    import riftbound_zero.network as network
    import riftbound_zero.train as reference
    import riftlab_farm.pool as pool
    import riftlab_farm.train as farm
    import riftlab_accel.inference as inference
    import riftlab_adaptive.training as training
    from . import network as canonical_network,data,search
    from .validation import update_bank
    changes=[]
    with adaptive.activated(execution,base,settings):
        def replace(obj,key,value):
            changes.append((obj,key,getattr(obj,key)));setattr(obj,key,value)
        try:
            for obj in (pool,farm):
                for key,value in {'provenance_for':provenance_for,'load_checkpoint':canonical_network.load_checkpoint,
                        'save_checkpoint':canonical_network.save_checkpoint,'Evaluator':canonical_network.Evaluator,
                        'read_shard':data.read_shard,'write_shard':data.write_shard}.items():replace(obj,key,value)
            replace(farm,'make_network',canonical_network.make_network)
            replace(reference,'search',search.search);replace(reference,'features_of',search.features_of)
            replace(network,'load_checkpoint',canonical_network.load_checkpoint);replace(network,'Evaluator',canonical_network.Evaluator)
            replace(inference,'NUM_FEATURES',10240)
            replace(training,'update_bank',update_bank)
            yield
        finally:
            for obj,key,value in reversed(changes):setattr(obj,key,value)
