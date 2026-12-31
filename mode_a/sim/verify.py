"""Compare every prompt and both observations, then time identical traces."""
from time import perf_counter
import random
import sys
import numpy as np
from riftbound_zero.game import CARD, Game as Reference
from .native import Game


class SetupReference(Reference):
    """Apply the opening draw and replacement ordering rules to the v4 oracle."""

    def draw(self, player, count=1):
        if count == 4 and getattr(self, "_deferred", 0) < 2:
            self._deferred = getattr(self, "_deferred", 0) + 1
            return
        super().draw(player, count)

    def kill(self, cid, reason="effect", trigger_batch=None):
        # CR 373.1.a. The legacy cleanup performs one death per pass in
        # slot order. Process Guardian Angel first so a player choosing
        # between attachments sees all the other simultaneous lethal units.
        if reason == "lethal damage":
            for player in (self.current_turn_player, 1 - self.current_turn_player):
                protected = []
                for unit in self.units(player):
                    damage = self.card(unit)["damage"]
                    if damage and damage >= self.might(unit) and any(
                        self.name(gear) == "Guardian Angel" for gear in self.attachments(unit)
                    ):
                        protected.append(unit)
                if len(protected) > 1:
                    # CR 373. The controller orders simultaneous replacements.
                    choices = [(CARD + self.relative_id(u, player), "Rescue first", u)
                               for u in protected]
                    return self.prompt(player, "guardian", choices, {"order_replacements": True})
                if protected:
                    return super().kill(protected[0], reason, trigger_batch)
        return super().kill(cid, reason, trigger_batch)

    def _choose(self, kind, player, value, ctx):
        if kind == "guardian" and ctx.get("order_replacements"):
            return super().kill(value, "lethal damage", self._lethal_batch)
        return super()._choose(kind, player, value, ctx)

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

