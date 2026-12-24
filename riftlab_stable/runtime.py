"""Separate provenance and process-local installation; legacy runs remain usable."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
from pathlib import Path

from riftlab_accel import runtime as accelerator

SETTINGS = None
CONTEXT = None


@dataclass(frozen=True)
class Settings:
    value_smoothing: float = .1
    holdout_games: int = 3
    minimum_validation_games: int = 6
    validation_nll_tolerance: float = .02
    promotion_games: int = 128
    promotion_score: float = .55
    promotion_p: float = .01

    def validate(self):
        if not 0 <= self.value_smoothing < 1 or self.holdout_games < 1 or self.minimum_validation_games < 1:
            raise ValueError("Invalid smoothing or whole-game validation settings")
        if self.validation_nll_tolerance < 0 or self.promotion_games < 2 or self.promotion_games % 2:
            raise ValueError("Invalid validation/promotion counts")
        if not .5 < self.promotion_score <= 1 or not 0 < self.promotion_p < 1:
            raise ValueError("Invalid promotion thresholds")


def source_hash():
    h = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        h.update(path.name.encode()); h.update(path.read_bytes())
    return h.hexdigest()


def configure(settings):
    global SETTINGS
    SETTINGS = settings if isinstance(settings,Settings) else Settings(**settings)
    SETTINGS.validate()


def provenance_for(module, game_config, execution=None, settings=None):
    settings = settings or SETTINGS
    if settings is None:
        raise RuntimeError("Stability settings were not configured")
    settings = settings if isinstance(settings,Settings) else Settings(**settings)
    settings.validate()
    return {**accelerator.provenance_for(module,game_config,execution), "stability": {
        "version":1, "source_sha256":source_hash(), "settings":asdict(settings),
        "targets":"stored outcomes stay exact; smoothing applies only inside value training loss",
        "validation":"whole-game split; inherited games are never treated as unseen",
        "actor":"retained champion; paired fresh-match promotion required"}}


def set_context(run, iteration, training, source_iteration):
    global CONTEXT
    CONTEXT = {"run":Path(run),"iteration":iteration,"training":training,"source_iteration":source_iteration}


@contextmanager
def activated(execution, settings):
    import riftlab_farm.pool as pool
    import riftlab_farm.train as train
    from .training import optimize
    global SETTINGS,CONTEXT
    previous_settings,previous_context = SETTINGS,CONTEXT
    with accelerator.activated(execution):
        original = pool.provenance_for,train.provenance_for,train.optimize
        configure(settings)
        pool.provenance_for = train.provenance_for = provenance_for
        train.optimize = optimize
        try:
            yield
        finally:
            pool.provenance_for,train.provenance_for,train.optimize = original
            SETTINGS,CONTEXT = previous_settings,previous_context
