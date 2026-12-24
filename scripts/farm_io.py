"""Windows-safe JSON storage for the farm launcher.

This storage-only adapter leaves the fingerprinted game, learning code and farm
package unchanged, so existing weights, optimizer/RNG state and cached games
remain compatible. It is installed in the coordinator process before training.
"""
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
import time

_WARNED_PROGRESS = set()
_SHARING_ERRORS = {5, 32, 33}


def _sharing_conflict(error):
    return isinstance(error, OSError) and getattr(error, "winerror", None) in _SHARING_ERRORS


def _replace_with_retry(source, target, timeout):
    deadline = time.monotonic() + timeout
    delay = .01
    while True:
        try:
            os.replace(source, target)
            return
        except OSError as error:
            remaining = deadline - time.monotonic()
            if not _sharing_conflict(error) or remaining <= 0:
                raise
            time.sleep(min(delay, remaining))
            delay = min(delay * 2, .2)


def atomic_json(path, value, *, retry_seconds=None):
    """Publish complete JSON or preserve the preceding version.

    Critical metadata still raises after bounded retries. Dashboard progress is
    optional: a persistent storage error warns once and the next game retries.
    """
    path = Path(path)
    progress = path.name == "progress.json" and path.parent.name == "farm"
    timeout = (.5 if progress else 5.0) if retry_seconds is None else retry_seconds
    if timeout < 0:
        raise ValueError("retry_seconds must be nonnegative")
    # Serialize before opening a file: invalid/nonfinite data always fails and
    # must not be mistaken for a harmless dashboard sharing conflict.
    payload = json.dumps(value, indent=2, allow_nan=False) + "\n"
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", delete=False,
                                         prefix=f".{path.name}.{os.getpid()}.", suffix=".tmp", dir=path.parent) as output:
            temporary = Path(output.name)
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        _replace_with_retry(temporary, path, timeout)
    except OSError:
        if not progress:
            raise
        key = str(path.resolve())
        if key not in _WARNED_PROGRESS:
            _WARNED_PROGRESS.add(key)
            logging.getLogger("riftlab.farm").warning(
                "Dashboard progress could not be updated; training continues and will retry on the next game.")
    finally:
        if temporary is not None and temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                # A scanner may also briefly hold the temporary file. It is
                # never considered a published result and is safe to leave.
                pass


def install(run=None):
    """Replace JSON writer references in this process without editing sources."""
    import riftbound_zero.train as reference
    reference._atomic_json = atomic_json
    for name in ("riftlab_farm.train", "riftlab_farm.pool", "riftlab_farm.remote"):
        module = sys.modules.get(name)
        if module is not None:
            module._atomic_json = atomic_json
    if run is not None:
        atomic_json(Path(run) / "farm" / "io-runtime.json", {
            "adapter": "windows-json-retry-v1", "at": datetime.now(timezone.utc).isoformat(),
            "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "scope": "JSON storage only; model, optimizer, RNG, engine and search semantics unchanged",
            "durable_retry_seconds": 5, "progress_retry_seconds": .5,
            "progress_failure": "warn once and continue"})
