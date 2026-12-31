"""Compare every prompt and both observations, then time identical traces."""
from time import perf_counter
import random
import sys
import numpy as np
from riftbound_zero.game import Game as Reference
from .native import Game


class SetupReference(Reference):
    """Defer only the two opening draws in the legacy oracle (CR 113–116)."""

    def draw(self, player, count=1):
        if count == 4 and getattr(self, "_deferred", 0) < 2:
            self._deferred = getattr(self, "_deferred", 0) + 1
            return
        super().draw(player, count)

    def _ask_mulligan(self, player):
        if self._deferred == 2:
            self._deferred = 3
            for seat in range(2):
                super().draw(seat, 4)
        super()._ask_mulligan(player)


def trace(seed):
    config = {"record_trace": False, "first_player": seed % 2}
    g, p = Game(seed, config), SetupReference(seed, config)
    rng = random.Random(seed)
    actions = []
    while not p.over:
        where = (seed, len(actions), p.decision['kind'], actions[-8:])
        assert g.to_move == p.to_move and g.legal() == p.legal(), (where, g.legal(), p.legal())
        for v in (0, 1):
            x, y = g.encode(v), p.encode(v)
            diff = np.flatnonzero(x != y)
            assert not len(diff), (where, v, diff[:8], x[diff][:8], y[diff][:8])
        if len(actions) % 29 == 0:
            world = g.clone()
            world.determinize(g.to_move, len(actions))
            assert np.array_equal(world.encode(g.to_move), g.encode(g.to_move)), where
        legal = g.legal()
        active = [a for a in legal if 100 <= a < 460]
        if active and rng.random() < .86:
            a = rng.choice(active)
        elif legal[0] in (0,1) and rng.random() < .85:
            a = legal[0]
        else:
            a = rng.choice(legal)
        actions.append(a)
        k, l = g.step(a), p.step(a)
        assert k == l, (where, a, k, l)
        assert len(actions) < 5000
    assert g.over and g.scores == p.scores and g.result() == p.result()
    return seed, config, actions


def replay(cls, traces):
    start = perf_counter()
    for seed, config, actions in traces:
        game = cls(seed, config)
        for action in actions:
            game.legal()
            game.step(action)
        assert game.over
    return perf_counter() - start


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions")
    traces = [trace(i) for i in range(int(sys.argv[1]) if len(sys.argv)>1 else 8)]
    n = sum(len(t[2]) for t in traces)
    print(len(traces), "games matched,", n, "decisions", flush=True)
    for cls in (SetupReference,Game,Game,SetupReference):
        print(cls.__module__, round(n / replay(cls,traces)), "steps/s",flush=True)

