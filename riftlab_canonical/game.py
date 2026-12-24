"""Same rules and trace keys; a versioned canonical neural observation."""
from riftbound_zero.game import Game as LegacyGame
from riftbound_zero.game import ENGINE_VERSION as PARENT_VERSION,TRAINING_PROVENANCE
from .encoding import encode,legacy_encode
import hashlib

ENGINE_VERSION=PARENT_VERSION+'-canonical-1'


class Game(LegacyGame):
    def encode(self,viewer):return encode(self,viewer)

    def observation_key(self,viewer):
        # Keep all existing replay/chance semantics. The neural policy map is
        # not a public revelation, especially when viewer != deciding player.
        digest=hashlib.blake2b(legacy_encode(self,viewer).tobytes(),digest_size=16).digest()
        return [int.from_bytes(digest[:8],'little'),int.from_bytes(digest[8:],'little')]
