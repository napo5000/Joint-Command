"""Ordinary equipment occupies space even when all ammunition was spent."""
from contextlib import closing
import os
from pathlib import Path
from types import SimpleNamespace
import unittest

from item_sizes import inventory_sizes
from maintenance import _empty_slots


def mounted(entries):
    return SimpleNamespace(files={k: (layer,) for k, (layer, _) in entries.items()},
                           read=lambda key: entries[key][1].encode())


class ItemSizeTests(unittest.TestCase):
    def test_modded_equipment_uses_inherited_and_overridden_sizes(self):
        vfs = mounted({
            'set/stuff/common/belt.pattern': (0, '{item {inventory {size 1 2}}}'),
            'set/stuff/main/belt.pattern': (1, '{item {inventory {size 3 2}}}'),
            'set/stuff/common/kit': (0, '{from "pattern belt" {inventory {weight 4}}}'),
            'set/stuff/other/tool': (2, '{from "kit" {entity "kit"} ;{inventory {size 1 1}}\n}'),
            'set/stuff/smoke/nbks.grenade': (2, '{from "kit" {inventory {size 2 1}}}'),
            'set/stuff/shell/round.ammo': (2, '{item {inventory {size 5 1}}}'),
            'set/stuff/mgun/mounted.weapon': (0, '{from "pattern belt"}'),
            'set/breed/other': (1, '{item {inventory {size 1 1}}}'),
        })
        self.assertEqual(inventory_sizes(vfs), {
            'kit': [3, 2], 'tool': [3, 2], 'nbks grenade': [2, 1], 'mounted': [3, 2]})

    def test_uncertain_footprints_do_not_override_safe_placement(self):
        vfs = mounted({
            'set/stuff/gear/kit': (0, '{item {inventory {size 1 1}}}'),
            'set/stuff/gear/bad': (0, '{from "kit" {inventory {size %x 1}}}'),
            'set/stuff/gear/invalid': (0, '{from "kit" {inventory {size 2 1}}'),
            'set/stuff/gear/multiple': (0, '{item {inventory {size 3 2} {size 1 1}}}'),
            'set/stuff/gear/unknown': (0, '{item {inventory {fsm "belt"}}}'),
            'set/stuff/gear/inner': (0, '{item {other {inventory {size 1 2}}}}'),
            'set/stuff/gear/a': (0, '{from "b"}'),
            'set/stuff/gear/b': (0, '{from "a"}'),
            'set/stuff/gear/tool': (1, '{item {inventory {size 2 1}}}'),
            'set/stuff/other/tool': (1, '{item {inventory {size 1 1}}}'),
        })
        self.assertEqual(inventory_sizes(vfs), {'kit': [1, 1]})

    def test_depleted_stack_fits_below_repair_kit_without_covering_can(self):
        sizes = inventory_sizes(mounted({
            'set/stuff/tools/repair_kit': (0, '{item {inventory {size 3 2}}}'),
            'set/stuff/capacity/can': (0, '{item {inventory {size 3 3}}}'),
        }))
        sizes['belt ammo'] = [3, 1]
        box = '{box {clear} {item "can" {cell 0 0}} {item "repair_kit" 3 {cell 3 0}}}'
        slots = _empty_slots(box, {'belt ammo': (50, '1')}, [6, 3], sizes, lambda n, weight: n)
        self.assertEqual(list(slots), [('belt ammo', (3, 2), 50)])

    @unittest.skipUnless(os.environ.get('JC_PARSER_GAME_ROOT'), 'requires installed MACE and Infantry Rebalanced')
    def test_installed_vehicle_equipment(self):
        from catalog import Resources
        from mod_stack import save_stack
        game = Path(os.environ['JC_PARSER_GAME_ROOT'])
        mods = save_stack('"mod_2905667604:0" "mod_3728547582:0"')
        with closing(Resources(game, mods)) as vfs:
            sizes = inventory_sizes(vfs)
        self.assertEqual(sizes['can'], [3, 3])
        self.assertEqual(sizes['repair_kit'], [3, 2])
        self.assertEqual(sizes['fire_extinguisher'], [2, 3])
        self.assertEqual(sizes['mg34_doubledrum'], [7, 2])
        self.assertEqual(sizes['nbks grenade'], [2, 1])


if __name__ == '__main__':
    unittest.main()
