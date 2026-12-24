from contextlib import contextmanager
from dataclasses import asdict,dataclass
import hashlib
from pathlib import Path

from riftlab_stable import runtime as stable

SETTINGS=None
BASE=None
CONTEXT=None


@dataclass(frozen=True)
class Settings:
    chunk_steps:int=8
    validation_games:int=48
    minimum_validation_games:int=24
    value_tolerance:float=.02
    policy_tolerance:float=.01
    minimum_joint_improvement:float=1e-6

    def validate(self):
        if any(not isinstance(v,int) or v<1 for v in (self.chunk_steps,self.validation_games,self.minimum_validation_games)):
            raise ValueError('Positive integer update/validation counts required')
        if self.minimum_validation_games>self.validation_games:raise ValueError('Validation minimum exceeds capacity')
        import math
        if any(not math.isfinite(v) or v<0 for v in (self.value_tolerance,self.policy_tolerance,self.minimum_joint_improvement)):
            raise ValueError('Finite nonnegative validation tolerances required')


def configure(base,settings):
    global BASE,SETTINGS
    BASE=base if isinstance(base,stable.Settings) else stable.Settings(**base)
    SETTINGS=settings if isinstance(settings,Settings) else Settings(**settings)
    BASE.validate();SETTINGS.validate()


def source_hash():
    h=hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob('*.py')):
        h.update(path.name.encode());h.update(path.read_bytes())
    return h.hexdigest()


def provenance_for(module,game_config,execution=None,base=None,settings=None):
    base=base or BASE;settings=settings or SETTINGS
    if base is None or settings is None:raise RuntimeError('Adaptive settings missing')
    settings=settings if isinstance(settings,Settings) else Settings(**settings);settings.validate()
    return {**stable.provenance_for(module,game_config,execution,base),'adaptive':{
        'version':1,'source_sha256':source_hash(),'settings':asdict(settings),
        'selection':'baseline competes with all chunk prefixes; lower game-weighted hard-value NLL + policy CE; separate component limits',
        'validation':'persistent reserved whole-game bank; original reservation origin retained across migration',
        'state':'retain weights and optimizer from same selected prefix; sampling RNG consumes every attempted step'}}


def set_context(run,iteration,training,origin,provenance):
    global CONTEXT
    CONTEXT={'run':Path(run),'iteration':iteration,'training':training,'source_iteration':origin,'provenance':provenance}


@contextmanager
def activated(execution,base,settings):
    import riftlab_farm.pool as pool
    import riftlab_farm.train as train
    from .training import optimize
    global SETTINGS,BASE,CONTEXT
    saved=SETTINGS,BASE,CONTEXT
    with stable.activated(execution,base):
        original=pool.provenance_for,train.provenance_for,train.optimize
        configure(base,settings)
        pool.provenance_for=train.provenance_for=provenance_for;train.optimize=optimize
        try:yield
        finally:
            pool.provenance_for,train.provenance_for,train.optimize=original
            SETTINGS,BASE,CONTEXT=saved
