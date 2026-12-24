"""Offline compatibility check for the exported remote-worker folder."""
import hashlib
import json
from pathlib import Path
import platform
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    manifest=json.loads((ROOT/"worker-manifest.json").read_text(encoding="utf-8"))
    for name,digest in manifest["sha256"].items():
        path=ROOT/name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError(f"Package file differs: {name}. Extract a fresh worker ZIP.")
    import numpy as np
    import torch
    actual={"python":platform.python_version(),"numpy":str(np.__version__),"torch":str(torch.__version__)}
    if actual!=manifest["runtime"]:
        raise ValueError(f"Runtime differs: found {actual}; required {manifest['runtime']}. Run setup-worker.cmd with the required Python.")
    from riftbound_zero import game
    from riftbound_zero.search import verify_core_pin
    from riftlab_farm.provenance import provenance_for
    verify_core_pin()
    expected=json.loads((ROOT/"expected-worker-provenance.json").read_text(encoding="utf-8"))
    if provenance_for(game,expected["game_config"])!=expected:
        raise ValueError("Worker source/runtime does not match the packaged trainer provenance.")
    print(f"Ready: {game.ENGINE_VERSION}; Python {actual['python']}; NumPy {actual['numpy']}; PyTorch {actual['torch']}; package and zero-core verified.")
    print("No coordinator contacted and no jobs started.")
    return 0


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except (ValueError,OSError,ImportError) as error:
        print(f"Worker check failed: {error}",file=sys.stderr)
        raise SystemExit(1)
