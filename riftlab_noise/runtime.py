"""Override only exploratory self-play's Dirichlet root-noise fraction."""
from contextlib import contextmanager
from functools import partial
import hashlib
import math
from pathlib import Path

from riftlab_fastplay import runtime as fastplay
from riftlab_fastplay.search import episode_search as fast_episode_search
from riftlab_fastplay.search import episode as fast_episode


def validate_fraction(fraction):
    if isinstance(fraction,bool) or not isinstance(fraction,(int,float)) or not math.isfinite(fraction) or not 0<=fraction<=1:
        raise ValueError('Root-noise fraction must be finite and between zero and one')


def source_hash():
    h=hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob('*.py')):
        h.update(path.name.encode());h.update(path.read_bytes())
    return h.hexdigest()


def provenance_for(module,game_config,execution=None,base=None,settings=None,*,noise_fraction=.1):
    validate_fraction(noise_fraction)
    p=fastplay.provenance_for(module,game_config,execution,base,settings)
    return {**p,'selfplay_noise':{'version':1,'source_sha256':source_hash(),'fraction':float(noise_fraction),
        'scope':'Dirichlet root noise in exploratory self-play only; evaluation and simulator search unchanged',
        'unchanged':'Dirichlet alpha, move temperature, simulations, rules, features, inference, loss and promotion'}}


def episode_search(game,evaluator,*,configured_fraction=.1,**kwargs):
    validate_fraction(configured_fraction)
    if kwargs.get('selfplay',False):
        kwargs['noise_fraction']=configured_fraction
    return fast_episode_search(game,evaluator,**kwargs)


def episode(*args,configured_fraction=.1,**kwargs):
    result=fast_episode(*args,**kwargs)
    if kwargs.get('network_seat') is None:
        result['selfplay_root_noise_fraction']=configured_fraction
    return result


@contextmanager
def activated(execution,base,settings,*,noise_fraction=.1):
    validate_fraction(noise_fraction)
    import riftbound_zero.train as reference
    import riftlab_farm.pool as pool
    import riftlab_farm.train as farm
    with fastplay.activated(execution,base,settings):
        saved=reference.search,reference.episode,pool.episode,pool.provenance_for,farm.provenance_for
        reference.search=partial(episode_search,configured_fraction=noise_fraction)
        reference.episode=pool.episode=partial(episode,configured_fraction=noise_fraction)
        pool.provenance_for=farm.provenance_for=partial(provenance_for,noise_fraction=noise_fraction)
        try:
            yield
        finally:
            reference.search,reference.episode,pool.episode,pool.provenance_for,farm.provenance_for=saved
