import unittest
from unittest.mock import patch
from riftlab_fastplay import choices
from scripts import rune_scan
from tests.test_rune_choices import fresh,energy


class RuneScanTests(unittest.TestCase):
    def test_native_traversal_through_alias_cycle_and_random_namespace(self):
        game=fresh()
        energy(game)
        first,second,_=game.runes[0]
        game.extra=[first]
        game.extra.append(game.extra)
        game.rng.selected={'nested':[second]}
        ids={id(r) for row in game.runes for r in row}
        self.assertEqual(rune_scan._rune_scan.scan(game,game.__dict__,ids,rune_scan.random_type),
                         {id(first),id(second)})
        game.board_alias=game.runes
        self.assertEqual(rune_scan.scan(game,ids),ids)

    def test_slot_reference_and_opaque_state_use_reference_rules(self):
        class Slot:
            __slots__=('value',)
        game=fresh()
        energy(game)
        game.extra=Slot()
        game.extra.value=game.runes[0][1]
        for extra,expected in [(game.extra,((460,462),(461,))), (object(),((460,),(461,),(462,)))]:
            game.extra=extra
            with patch.object(choices,'_externally_referenced',rune_scan.scan):
                self.assertEqual(choices.action_groups(game),expected)
