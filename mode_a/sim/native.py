"""Opt-in v4 adapter to the native simulator. No training starts on import."""
import ctypes as C
import hashlib
from pathlib import Path
import sys
import weakref

import numpy as np

NUM_ACTIONS, NUM_FEATURES = 2048, 8192
ENGINE_VERSION = "riftlab-sim-v1-mirror"
HERE = Path(__file__).resolve().parent
LIBRARY = HERE / "target" / "release" / (
    "riftlab_sim.dll" if sys.platform == "win32" else
    "libriftlab_sim.dylib" if sys.platform == "darwin" else "libriftlab_sim.so"
)
# PyDLL keeps the GIL around each call. A handle always has one owner.
_lib = C.PyDLL(str(LIBRARY))
TRAINING_PROVENANCE = {
    "binary_sha256": hashlib.sha256(LIBRARY.read_bytes()).hexdigest(),
    "rule_input": "supplied mirror / v4 features",
    "status": "experimental",
}


def _bind(name, result, *args):
    fn = getattr(_lib, "rl_" + name)
    fn.restype, fn.argtypes = result, args
    return fn


Ptr, Size, U64 = C.c_void_p, C.c_size_t, C.c_uint64
if _bind("abi", C.c_uint32)() != 1:
    raise RuntimeError("Rebuild the matching simulator library")
_new = _bind("new", Ptr, U64, Size)
_clone = _bind("clone", Ptr, Ptr)
_free = _bind("free", None, Ptr)
_info = _bind("info", C.c_int64, Ptr, Size)
_legal = _bind("legal", Size, Ptr, Ptr, Size, C.c_bool)
_encode = _bind("encode", C.c_bool, Ptr, Size, Ptr, Size)
_transition = _bind("transition", C.c_int, Ptr, Size, U64, C.c_bool)


def _seed(n):
    if type(n) is not int or not 0 <= n < 2**64:
        raise ValueError("seed must be an unsigned 64-bit integer")
    return n


class Game:
    n_players, team_size, deferred = 2, 1, False
    __slots__ = ("_g", "seed", "_root", "_compact", "__weakref__")

    def _own(self, handle, seed, root, compact):
        if not handle:
            raise ValueError("invalid deal")
        self._g, self.seed, self._root, self._compact = handle, seed, root, compact
        weakref.finalize(self, _free, handle)

    def __init__(self, seed=1, config=None):
        config = dict(config or {})
        first = config.pop("first_player", 0)
        compact = config.pop("compact_runes", False)
        trace = config.pop("record_trace", False)
        if config or type(first) is not int or first not in (0, 1) or type(compact) is not bool or trace:
            raise ValueError("Use first_player (0 or 1), compact_runes (bool), and store the trace externally")
        self._own(_new(_seed(seed), first), seed, None, compact)

    def clone(self):
        other = type(self).__new__(type(self))
        other._own(_clone(self._g), self.seed, self._root, self._compact)
        return other

    def __reduce__(self):
        raise TypeError("Use clone() or replay the seed and actions in another process")

    @property
    def to_move(self):
        return _info(self._g, 0)

    @property
    def turn(self):
        return _info(self._g, 1)

    @property
    def scores(self):
        return [_info(self._g, i) for i in (2, 3)]

    @property
    def current_turn_player(self):
        return _info(self._g, 6)

    @property
    def over(self):
        return _info(self._g, 4) != -1

    @property
    def aborted(self):
        return _info(self._g, 4) == -2

    @property
    def termination_reason(self):
        return "engine_fault" if self.aborted else "victory_score" if self.over else None

    def result(self):
        winner = _info(self._g, 4)
        if winner < 0:
            raise ValueError("no outcome")
        return [float(winner == i) for i in range(2)]

    def margin(self, seat):
        if seat not in (0, 1):
            raise ValueError("bad seat")
        scores = self.scores
        return (scores[seat] - scores[1-seat]) / 8

    def legal(self):
        buffer = (Size * NUM_ACTIONS)()
        n = _legal(self._g, buffer, NUM_ACTIONS, self._compact)
        if n > NUM_ACTIONS:
            raise RuntimeError("action buffer overflow")
        return buffer[:n]

    def encode(self, viewer):
        row = np.empty(NUM_FEATURES, dtype=np.float32)
        if viewer not in (0, 1) or not _encode(self._g, viewer, row.ctypes.data, row.size):
            raise ValueError("bad observation request")
        return row

    def determinize(self, viewer, seed):
        if viewer not in (0, 1) or _transition(self._g, viewer, _seed(seed), True):
            raise ValueError("cannot sample from this seat")
        self._root = viewer

    def observation_key(self, viewer):
        raw = hashlib.blake2b(self.encode(viewer), digest_size=16).digest()
        return [int.from_bytes(raw[:8], "little"), int.from_bytes(raw[8:], "little")]

    def step(self, action):
        viewer = self.to_move if self._root is None else self._root
        if type(action) is not int or not 0 <= action < NUM_ACTIONS:
            raise ValueError("invalid action ID")
        rc = _transition(self._g, action, 0, False)
        if rc == 1:
            raise ValueError(f"illegal action {action}")
        if rc:
            raise RuntimeError("aborted native transition")
        return [] if self.over else self.observation_key(viewer)

    def force_chance(self, keys):
        if keys:
            raise ValueError("set chance_k=0")

