"""CPU adapter over the pinned, unmodified zero-core reference PUCT search.

This intentionally uses Gregg's ``zero.mcts`` rather than reimplementing its
selection/backup logic. The native SearchDriver can replace this backend after
the rules engine passes its correctness gates.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import random
import subprocess
import sys
import time
from typing import Any, Callable

import numpy as np

NUM_FEATURES = 10240
NUM_ACTIONS = 2048
CORE_PIN = "9538e15d1b1239e5ea49570b23e39713dcbd4363"
CORE_ROOT = Path(__file__).resolve().parents[1] / "third_party" / "zero-core"
_core_python = CORE_ROOT / "python"
if not (_core_python / "zero" / "mcts.py").is_file():
    raise ImportError("Pinned zero-core is missing. Run scripts/bootstrap_zero.py first.")
_have = sys.modules.get("zero")
if _have is not None and Path(_have.__file__).resolve().parent != (_core_python / "zero").resolve():
    raise ImportError("A different zero-core is already imported; use this checkout's pinned core.")
if str(_core_python) not in sys.path:
    sys.path.insert(0, str(_core_python))
from zero import mcts as core_mcts  # noqa: E402


def verify_core_pin() -> str:
    """Fail on a moved pin or dirty search/network implementation."""
    result = subprocess.run(
        ["git", "-C", str(CORE_ROOT), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    if result != CORE_PIN:
        raise ValueError(f"zero-core revision {result} differs from pinned {CORE_PIN}")
    dirty = subprocess.run(
        ["git", "-C", str(CORE_ROOT), "diff", "--", "python/zero", "crates/search"],
        capture_output=True, text=True, check=True,
    ).stdout
    if dirty:
        raise ValueError("Pinned zero-core search/network files have local modifications")
    return result


class SearchDeadline(TimeoutError):
    """The caller's wall-clock budget expired before a decision completed."""


def features_of(game: Any, viewer: int) -> np.ndarray:
    from .encoding import encode
    row = np.asarray(encode(game, viewer), dtype=np.float32)
    if row.shape != (NUM_FEATURES,):
        raise ValueError(f"Engine returned feature shape {row.shape}; expected ({NUM_FEATURES},)")
    if not np.isfinite(row).all():
        raise ValueError("Engine returned non-finite features")
    return row


def legal_of(game: Any) -> list[int]:
    raw = game.legal()
    if not isinstance(raw, (list, tuple, np.ndarray)):
        raise ValueError("Engine legal() must return an ordered sequence")
    actions = [int(a) for a in raw]
    if any(isinstance(a, (bool, np.bool_)) or int(a) != a for a in raw):
        raise ValueError("Legal action IDs must be integers")
    if len(actions) != len(set(actions)) or any(a < 0 or a >= NUM_ACTIONS for a in actions):
        raise ValueError("Legal action IDs are duplicate or outside the versioned action space")
    if not game.over and not actions:
        raise ValueError("A nonterminal engine state has no legal actions")
    return actions


class _Horizon:
    """Limit a search world's forced single-action chains, not the real game.

    zero.mcts evaluates an ``aborted`` leaf with the network; it never assigns
    that nonterminal position a made-up win/draw outcome.
    """
    def __init__(self, game: Any, max_steps: int, deadline: float | None, steps: int = 0):
        self.game, self.max_steps, self.deadline, self.steps = game, max_steps, deadline, steps

    def clone(self):
        return _Horizon(self.game.clone(), self.max_steps, self.deadline)

    def __getattr__(self, name):
        if name in ("deferred", "aborted"):
            return bool(getattr(self.game, name, False))
        if name == "team_size":
            return int(getattr(self.game, name, 1))
        if name == "n_players":
            return int(getattr(self.game, name, 2))
        return getattr(self.game, name)

    @property
    def over(self):
        return bool(self.game.over or self.steps >= self.max_steps)

    @property
    def aborted(self):
        return bool(getattr(self.game, "aborted", False) or (not self.game.over and self.steps >= self.max_steps))

    def legal(self):
        return legal_of(self.game)

    def step(self, action):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise SearchDeadline("Search wall-clock budget expired")
        self.steps += 1
        keys = self.game.step(int(action))
        if keys is None:
            raise ValueError("Engine step() must return chance keys, including [] when none")
        return list(keys)

    def force_chance(self, keys):
        if keys:
            self.game.force_chance(keys)


@dataclass(frozen=True)
class SearchResult:
    actions: tuple[int, ...]
    policy: np.ndarray
    visits: np.ndarray
    win: tuple[float, float]
    simulations: int
    elapsed_seconds: float
    priors: np.ndarray

    def choose(self, rng: np.random.Generator, temperature: float = 0.0) -> int:
        if temperature < 0 or not math.isfinite(temperature):
            raise ValueError("temperature must be finite and nonnegative")
        if temperature == 0:
            return self.actions[max(range(len(self.actions)), key=lambda i: (self.visits[i], self.priors[i]))]
        weights = self.policy.astype(np.float64)
        positive = weights > 0
        logits = np.full(weights.shape, -np.inf)
        logits[positive] = np.log(weights[positive]) / temperature
        weights = np.exp(logits - np.max(logits))
        weights /= weights.sum()
        return self.actions[int(rng.choice(len(self.actions), p=weights))]


def search(
    game: Any,
    evaluator: Callable[[np.ndarray, list[int], int], tuple[Any, Any, Any]],
    *,
    simulations: int = 32,
    seed: int = 1,
    c_puct: float = 1.5,
    selfplay: bool = False,
    dirichlet_alpha: float = 0.3,
    noise_fraction: float = 0.25,
    deadline: float | None = None,
    max_search_steps: int = 1024,
) -> SearchResult:
    """Search a legal root, sampling only hidden worlds allowed by the engine.

    The evaluator returns legal-action priors plus two-seat value and margin
    vectors RELATIVE to the leaf decider. Result.win uses absolute seats.
    """
    if game.over:
        raise ValueError("Cannot search a terminal state")
    if not isinstance(simulations, int) or simulations < 1:
        raise ValueError("simulations must be a positive integer")
    if c_puct <= 0 or not math.isfinite(c_puct) or max_search_steps < 1:
        raise ValueError("Invalid search budget")
    if dirichlet_alpha <= 0 or not 0 <= noise_fraction <= 1:
        raise ValueError("Invalid root-noise settings")
    actions = legal_of(game)
    viewer = game.to_move
    if viewer not in (0, 1):
        raise ValueError("The engine must identify the deciding seat as 0 or 1")
    rng, noise_rng = random.Random(int(seed)), np.random.default_rng(int(seed))
    tree = core_mcts.Tree(_Horizon(game, max_search_steps, deadline), redet=True, rng=rng)
    start, root_expanded = time.monotonic(), False
    for _ in range(simulations):
        if deadline is not None and time.monotonic() >= deadline:
            raise SearchDeadline("Search wall-clock budget expired")
        request = core_mcts.simulate(tree, rng, c_puct, chance_k=0, margin_w=0.0)
        if request is not None:
            node, leaf, path = request
            priors, value, margin = evaluator(features_of(leaf, node.player), list(node.acts), 2)
            priors, value, margin = (np.asarray(v, dtype=np.float64) for v in (priors, value, margin))
            if priors.shape != (len(node.acts),) or value.shape != (2,) or margin.shape != (2,):
                raise ValueError("Evaluator returned incompatible policy/value shapes")
            if not all(np.isfinite(v).all() for v in (priors, value, margin)):
                raise ValueError("Evaluator returned a non-finite prediction")
            if (priors < 0).any() or (value < 0).any() or abs(value.sum() - 1) > 1e-5:
                raise ValueError("Evaluator returned invalid probabilities")
            if len(priors):
                if priors.sum() <= 0:
                    raise ValueError("Evaluator policy has no positive mass")
                priors = priors / priors.sum()
            core_mcts.expand_and_backup(node, path, priors.tolist(), value.tolist(), margin.tolist(), 2, tree=tree)
            if node is tree.root and not root_expanded:
                root_expanded = True
                if selfplay and len(actions) > 1:
                    core_mcts.add_noise(node, dirichlet_alpha, noise_fraction, noise_rng)
    policy = np.asarray(core_mcts.visits_target(tree.root), dtype=np.float32)
    win = core_mcts.root_win(tree.root)
    if win is None:
        # With one simulation only the root is expanded; its vec is an actual
        # network prediction, not a sampled terminal result.
        win = tree.root.vec
    return SearchResult(tuple(actions), policy, np.asarray(tree.root.Nv, dtype=np.int64),
                        (float(win[0]), float(win[1])), simulations, time.monotonic() - start, np.asarray(tree.root.P0, dtype=np.float64))
