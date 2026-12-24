"""Canonical shard format with strict provenance and the new observation width."""
import json
import os
from pathlib import Path
import numpy as np
from .encoding import NUM_FEATURES,NUM_ACTIONS
from riftbound_zero.train import _canonical

def write_shard(path: Path, rows, provenance):
    """Compressed non-pickle arrays, sparse legal policy, exact terminal labels."""
    path.parent.mkdir(parents=True, exist_ok=True)
    offsets, action, policy = [0], [], []
    for row in rows:
        action.extend(row["legal"])
        policy.extend(row["policy"])
        offsets.append(len(action))
    arrays = {
        "features": np.stack([row["x"] for row in rows]) if rows else np.empty((0, NUM_FEATURES), np.float32),
        "offsets": np.asarray(offsets, np.int64), "actions": np.asarray(action, np.int32),
        "policy": np.asarray(policy, np.float32),
        "value": np.stack([row["value"] for row in rows]) if rows else np.empty((0, 2), np.float32),
        "player": np.asarray([row["player"] for row in rows], np.int8),
        "provenance": np.asarray(_canonical(provenance)),
    }
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    try:
        with temp.open("wb") as stream:
            np.savez_compressed(stream, **arrays)
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def read_shard(path: Path, provenance):
    with np.load(path, allow_pickle=False) as data:
        if str(data["provenance"].item()) != _canonical(provenance):
            raise ValueError(f"Training data provenance differs: {path.name}")
        x, z, players = data["features"], data["value"], data["player"]
        offsets, acts, pi = data["offsets"], data["actions"], data["policy"]
        if x.ndim != 2 or x.shape[1] != NUM_FEATURES or z.shape != (len(x), 2) or len(offsets) != len(x) + 1:
            raise ValueError("Invalid training shard dimensions")
        if not np.isfinite(x).all() or not np.isfinite(z).all() or not np.isfinite(pi).all():
            raise ValueError("Non-finite training shard")
        rows = []
        for index in range(len(x)):
            a, b = int(offsets[index]), int(offsets[index + 1])
            legal, policy = acts[a:b], pi[a:b]
            if not len(legal) or len(set(legal.tolist())) != len(legal) or (legal < 0).any() or (legal >= NUM_ACTIONS).any():
                raise ValueError("Invalid training shard legal mask")
            if (policy < 0).any() or abs(policy.sum() - 1) > 1e-5 or abs(z[index].sum() - 1) > 1e-5:
                raise ValueError("Invalid training target probabilities")
            rows.append({"x": x[index].copy(), "legal": tuple(int(v) for v in legal),
                         "policy": policy.copy(), "value": z[index].copy(), "player": int(players[index])})
        return rows

