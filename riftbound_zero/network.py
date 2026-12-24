"""The pinned zero-core residual policy/value network and guarded checkpoints."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
import torch

from .search import CORE_PIN, NUM_ACTIONS, NUM_FEATURES  # puts the pinned core on sys.path
from zero.net import Net as CoreNet

FORMAT = "riftbound-zero-reference-checkpoint"
FORMAT_VERSION = 1
GAME_NAME = "irelia-mirror-reference-v1"


def make_network(*, hidden: int = 64, blocks: int = 2, seed: int = 1) -> CoreNet:
    if not isinstance(hidden, int) or hidden < 8 or not isinstance(blocks, int) or blocks < 0:
        raise ValueError("hidden must be >= 8 and blocks nonnegative")
    torch.manual_seed(int(seed))
    return CoreNet(NUM_FEATURES, NUM_ACTIONS, hidden=hidden, blocks=blocks, seats=2,
                   game=GAME_NAME, head=hidden).cpu().eval()


class Evaluator:
    """Single-leaf CPU inference with strict feature and legal-action masks."""
    def __init__(self, model: CoreNet):
        self.model = model

    def __call__(self, features, legal, players=2):
        if players != 2:
            raise ValueError("The Irelia mirror has exactly two seats")
        x = np.asarray(features, dtype=np.float32)
        if x.shape != (NUM_FEATURES,) or not np.isfinite(x).all():
            raise ValueError("The network requires exactly 8192 finite features")
        if len(set(legal)) != len(legal) or any(a < 0 or a >= NUM_ACTIONS for a in legal):
            raise ValueError("Invalid network legal-action mask")
        self.model.eval()
        with torch.inference_mode():
            policy, value, margin = self.model(torch.from_numpy(x.copy()).unsqueeze(0), torch.tensor([2]))
            p = torch.softmax(policy[0, list(legal)], dim=0).cpu().numpy() if legal else np.empty(0, np.float32)
            v = torch.softmax(value[0], dim=0).cpu().numpy()
            m = margin[0].cpu().numpy()
        return p, v, m


def _finite_state(state):
    for name, tensor in state.items():
        if torch.is_floating_point(tensor) and not torch.isfinite(tensor).all():
            raise ValueError(f"Refusing to save non-finite model parameter {name}")


def save_checkpoint(path: str | Path, model: CoreNet, *, provenance: dict[str, Any],
                    iteration: int, optimizer=None, rng_state=None, extra=None):
    """Atomic local checkpoint; optimizer and RNG states make continuation real."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _finite_state(model.state_dict())
    payload = {
        "format": FORMAT, "version": FORMAT_VERSION, "core_revision": CORE_PIN,
        "architecture": dict(model.config), "provenance": provenance,
        "iteration": int(iteration), "state_dict": model.state_dict(),
        "optimizer": optimizer.state_dict() if optimizer is not None else None,
        "rng_state": rng_state or {}, "extra": extra or {},
    }
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        torch.save(payload, temp)
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def load_checkpoint(path: str | Path, *, provenance: dict[str, Any] | None = None):
    # Our format contains only tensors and primitive containers. No arbitrary
    # pickle globals or executable model classes are accepted.
    payload = torch.load(Path(path), map_location="cpu", weights_only=True)
    if payload.get("format") != FORMAT or payload.get("version") != FORMAT_VERSION:
        raise ValueError("Unsupported reference-backend checkpoint format")
    if payload.get("core_revision") != CORE_PIN:
        raise ValueError("Checkpoint uses a different zero-core revision")
    if provenance is not None and payload.get("provenance") != provenance:
        raise ValueError("Checkpoint engine/deck/rules/config fingerprint differs from this run")
    arch = payload.get("architecture", {})
    if (arch.get("features"), arch.get("actions"), arch.get("seats"), arch.get("game")) != (
        NUM_FEATURES, NUM_ACTIONS, 2, GAME_NAME
    ):
        raise ValueError("Checkpoint feature/action layout is incompatible")
    model = make_network(hidden=arch["hidden"], blocks=arch["blocks"])
    if arch != model.config:
        raise ValueError("Checkpoint architecture is incompatible")
    model.load_state_dict(payload["state_dict"], strict=True)
    _finite_state(model.state_dict())
    return model.eval(), payload
