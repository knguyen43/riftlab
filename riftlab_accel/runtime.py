"""Explicit device selection and provenance for accelerated continuation runs."""
import hashlib
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path

import torch

from riftlab_farm.provenance import provenance_for as farm_provenance

_EXECUTION = None


def select_device(backend, index=0):
    if backend == "cpu":
        return torch.device("cpu"), "CPU"
    if backend == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA was requested but is unavailable; refusing a silent CPU fallback")
        return torch.device(f"cuda:{index}"), torch.cuda.get_device_name(index)
    if backend == "directml":
        import torch_directml
        if not 0 <= index < torch_directml.device_count():
            raise RuntimeError("The selected DirectML GPU is unavailable")
        device = torch_directml.device(index)
        torch.ones(1).to(device).cpu()  # verify actual device allocation/dispatch
        return device, torch_directml.device_name(index).rstrip("\x00")
    raise ValueError("backend must be cpu, cuda or directml")


def execution_settings(backend="directml", index=0, max_batch=64, wait_ms=1.0, response_timeout=120):
    if max_batch < 1 or wait_ms < 0 or response_timeout <= 0:
        raise ValueError("Invalid inference batching settings")
    _, name = select_device(backend, index)
    return {"backend": backend, "device_index": index, "adapter": name, "dtype": "float32",
            "max_batch": max_batch, "wait_ms": wait_ms, "response_timeout": response_timeout,
            "directml_version": version("torch-directml") if backend == "directml" else None,
            "training": "AdamW; same policy/value objective; L2 clip 5; foreach disabled",
            "arithmetic": "GPU/batch float32 rounding; no cross-device bitwise reproducibility claim"}


def configure(execution):
    global _EXECUTION
    _EXECUTION = dict(execution)


def source_hash():
    h = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        h.update(path.name.encode()); h.update(path.read_bytes())
    return h.hexdigest()


def provenance_for(module, game_config, execution=None):
    execution = execution or _EXECUTION
    if execution is None:
        raise RuntimeError("Acceleration settings were not configured")
    return {**farm_provenance(module, game_config), "acceleration": {
        "format": "riftlab-batched-accelerator", "version": 1,
        "source_sha256": source_hash(), "execution": execution}}


def assert_semantics(saved, module, game_config):
    """Allow an explicitly recorded runtime/device transfer, never changed rules."""
    expected = farm_provenance(module, game_config)
    ignored = {"runtime", "acceleration"}
    if "farm" not in saved:
        ignored.add("farm")
    old = {k: v for k, v in saved.items() if k not in ignored}
    current = {k: v for k, v in expected.items() if k not in ignored}
    if old != current:
        changed = sorted(k for k in old.keys() | current.keys() if old.get(k) != current.get(k))
        raise ValueError("Device transfer changes engine/search/network/deck semantics: " + ", ".join(changed))


def install(execution):
    """Process-local adapters. CPU trainers in other processes stay unchanged."""
    import riftlab_farm.pool as pool
    import riftlab_farm.train as train
    from riftlab_accel.training import optimize
    from scripts.farm_io import atomic_json
    configure(execution)
    pool.provenance_for = provenance_for
    train.provenance_for = provenance_for
    train.optimize = optimize
    pool._atomic_json = train._atomic_json = atomic_json


@contextmanager
def activated(execution):
    import riftlab_farm.pool as pool
    import riftlab_farm.train as train
    global _EXECUTION
    previous = _EXECUTION
    saved = [(obj, key, getattr(obj, key)) for obj, key in (
        (pool, "provenance_for"), (train, "provenance_for"), (train, "optimize"),
        (pool, "_atomic_json"), (train, "_atomic_json"))]
    install(execution)
    try:
        yield
    finally:
        for obj, key, value in saved:
            setattr(obj, key, value)
        _EXECUTION = previous
