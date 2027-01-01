"""Lossless V2 input layout for the registered-game rl_pair/rl_actor ABI.

Keep all v1 inputs that can vary in normal 29-list play. This layout is
specific to that simulator and does not apply to arbitrary host-injected
effect programs. Re-audit new writers before changing simulator versions.
All indices are absolute, zero based, in the original 16,466-float row.
"""
import numpy as np


CARDS = 80
GLOBAL = 5120
EXTRA = 8516
IDS = 16384
WIDTH = IDS + CARDS + 2


def _layout():
    keep = np.zeros(WIDTH, dtype=bool)
    # Generalist.forward already ignores the old 30-card one-hot. rl_actor
    # appends the equivalent visible identity + 1, or 0 for a masked card.
    keep[:GLOBAL].reshape(CARDS, 64)[:, 30:] = True
    keep[IDS:] = True

    # view.rs Game::encode. Preserve every 64-wide stack/trigger slot,
    # including those not reached in a given batch, and all rare decisions.
    g = keep[GLOBAL:EXTRA]
    for seat in (0, 1):
        g[seat*32:seat*32+15] = True
        g[80+seat*8:87+seat*8] = True
    g[64:80] = True           # phase and turn
    g[96:127] = True          # all 31 prompt kinds
    g[128:276] = True         # announcement, move group and destinations
    g[280:292] = True         # facedown metadata and payment
    g[320:2889] = True        # 32 stack + 8 pending items, combat state
    g[2896:] = True           # assignment, runes and extended card features

    # primitives/encoding.rs and competitive.rs. rl_pair starts Game::deal
    # without a custom native_effect::Setup. In the pilot registry no card
    # grants a VM ability, installs a watcher/callback or writes a VM counter.
    # Their reserved blocks therefore stay zero. Keep all 48 token slots.
    x = keep[EXTRA:IDS]
    x[:320] = True            # both resource blocks, costs, counters and forecast
    x[320:320+48*24] = True
    x[1480:1560] = True       # inspected deck positions (physical cards only)
    # The only generic layer created by the registered handlers is
    # Modifier::OnDefense(2) in "fort". It can change the first stat of
    # any of the 128 objects, including tokens. Keep every such channel.
    x[2600:2600+128*16:16] = True
    x[-124:] = True           # Baron Pit, hidden field, extra IDs and triggers
    return keep


_KEEP = _layout()
_DROPPED = np.flatnonzero(~_KEEP[GLOBAL:IDS]) + GLOBAL


def global_indices():
    """Absolute columns for the reduced global linear layer."""
    return np.flatnonzero(_KEEP[GLOBAL:IDS]).astype(np.int64) + GLOBAL


def actor_indices():
    """80 x 34 card features, compact globals, then 82 categorical IDs."""
    return np.flatnonzero(_KEEP).astype(np.int64)


def assert_compatible(rows):
    """Audit one original observation or a batch before compacting it."""
    rows = np.asarray(rows)
    if rows.ndim not in (1, 2) or rows.shape[-1] != WIDTH:
        raise ValueError(f"Expected original actor rows of width {WIDTH}")
    dropped = rows[..., _DROPPED]
    if dropped.any():
        j = np.flatnonzero(dropped)[0] % len(_DROPPED)
        raise ValueError(f"Compact layout misses active global at {_DROPPED[j]}")
