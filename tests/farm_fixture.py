"""Importable short engine for real spawned-process trainer integration tests."""
import copy
import os
import numpy as np

ENGINE_VERSION = "farm-fixture-v1"


class Game:
    n_players, team_size, deferred, aborted = 2, 1, False, False

    def __init__(self, seed=0, config=None):
        self.left = (config or {}).get("stones", 4)
        self.crash = (config or {}).get("crash", False)
        self.over, self.to_move, self.winner = False, seed % 2, None
        self.termination_reason = None

    def legal(self):
        return list(range(min(2, self.left))) if not self.over else []

    def step(self, action):
        if self.crash:
            os._exit(23)
        if action not in self.legal():
            raise ValueError("Illegal fixture action")
        self.left -= action + 1
        if self.left == 0:
            self.over, self.winner = True, self.to_move
            self.termination_reason = "empty_pile"
        else:
            self.to_move = 1 - self.to_move
        return []

    def result(self):
        return [float(p == self.winner) for p in (0,1)]

    def encode(self, viewer):
        result = np.zeros(8192, np.float32)
        result[0], result[1] = self.left / 10, float(viewer == self.to_move)
        return result

    def clone(self):
        return copy.deepcopy(self)

    def determinize(self, viewer, seed):
        pass

    def margin(self, seat):
        return 0
