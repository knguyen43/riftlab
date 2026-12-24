"""Native identity traversal for supported state graphs, with the original scanner as fallback."""
from random import Random
from riftlab_fastplay import choices
from . import _rune_scan

reference = choices._externally_referenced
# The reference visits __dict__ plus Python slots. Use its fallback for any Random layout with slots.
random_type = Random if not any(cls.__dict__.get('__slots__') for cls in Random.__mro__) else None


def scan(game, rune_ids):
    found = _rune_scan.scan(game, game.__dict__, rune_ids, random_type)
    return reference(game, rune_ids) if found is None else found


def install():
    choices._externally_referenced = scan
