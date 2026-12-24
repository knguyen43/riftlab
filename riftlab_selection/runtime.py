"""Versioned adapters for the selection-only champion 359 experiment."""
from contextlib import contextmanager
import hashlib
from pathlib import Path

from riftlab_canonical import runtime as canonical


def source_hash():
    h=hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob('*.py')):
        h.update(path.name.encode());h.update(path.read_bytes())
    return h.hexdigest()


def provenance_for(module,game_config,execution=None,base=None,settings=None):
    p=canonical.provenance_for(module,game_config,execution,base,settings)
    return {**p,'selection':{'version':1,'source_sha256':source_hash(),'prefixes':[1,2,4,8,16,32,64],
        'score':'game-weighted smoothed-value CE plus policy CE; same smoothing as training',
        'guards':'unchanged hard-outcome NLL and policy CE limits versus baseline',
        'state':'baseline selectable; keep matching weights and Adam; RNG consumes all attempts',
        'experiment':'selection only; retained-champion actor, canonical encoding, search, temperature and optimizer unchanged'}}


@contextmanager
def activated(execution,base,settings):
    import riftlab_farm.pool as pool
    import riftlab_farm.train as farm
    from .training import optimize
    with canonical.activated(execution,base,settings):
        saved=pool.provenance_for,farm.provenance_for,farm.optimize
        pool.provenance_for=farm.provenance_for=provenance_for;farm.optimize=optimize
        try:yield
        finally:pool.provenance_for,farm.provenance_for,farm.optimize=saved
