"""Additional execution provenance without changing the reference backend."""
import hashlib
from pathlib import Path

from riftbound_zero.train import provenance_for as reference_provenance


def source_hash():
    digest = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def provenance_for(module, game_config):
    return {**reference_provenance(module, game_config),
            "farm": {"format": "riftlab-local-farm", "version": 1, "source_sha256": source_hash(),
                     "ordering": "seed order before optimization", "validation": "replay every game"}}
