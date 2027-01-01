"""Mounted infantry supplies, AP limits and preservation of live inventory records."""
from decimal import Decimal
import json
from types import SimpleNamespace
import unittest

from human_supplies import human_catalog, refill_human
from item_sizes import inventory_stats


BREED = 'mp/custom/engineer'
AMMO = 'rifle clip ammo'


def rules_for(kit, box='8 3', new_item='1.25', weight='2'):
    files = {
        'set/breed/'+BREED+'.set': '{breed {inventory '+kit+'}}',
        'set/stuff/med/bandage': '{item {inventory {size 2 1}{weight 100}}}',
        'set/stuff/explosive/s.mine': '{item {inventory {size 1 2}{weight 100}}}',
        'set/stuff/grenade/smoke.grenade': '{item {inventory {size 1 1}{weight 100}}}',
        'set/stuff/special/wirecutters': '{item {inventory {size 2 1}}}',
        'set/stuff/special/repair_kit': '{item {inventory {size 2 1}{block 5}}}',
        'set/stuff/head/helmet': '{item {inventory {size 2 1}}}',
        'set/stuff/rifle/custom': '{weapon {filling "ammo rifle clip" 8}{inventory {size 4 1}}}',
        'properties/human.ext': '{extender "inventory" {box {Size '+box+'}} {hand_left}}',
    }
    vfs = SimpleNamespace(files={k: (1,) for k in files}, read=lambda k: files[k].encode())
    stats = inventory_stats(vfs)
    resources = '{custom {ResupplyCost {Human {NewItem '+new_item+' AP}{Weight '+weight+' AP}}}}'
    table = human_catalog(vfs, resources, {AMMO: '12.5'}, stats, {AMMO: [8, '12.5']})
    sizes = {k: v['size'] for k, v in stats.items()}
    return {'human_supplies': json.loads(json.dumps(table)), 'ammo_rate': weight,
            'ammo_sizes': {**sizes, AMMO: [1, 1]}}


def inventory(items):
    return '{Inventory 0x80bb {box {clear}'+items+'}}'


class HumanSupplyTests(unittest.TestCase):
    def test_engineer_replaces_tools_mines_and_consumables_only(self):
        rules = rules_for('{item "s mine" 2.5 0.5}{item "wirecutters"}{item "bandage" 3.5 0.5}'
                          '{item "smoke grenade" 1.25 0.5}{item "repair_kit" 3}{item "helmet"}')
        saved = inventory('{item "bandage" {cell 0 0}}{item "repair_kit" {cell 2 0}}')
        out, cost = refill_human(saved, BREED, rules)
        self.assertEqual(cost, Decimal('10'))
        self.assertEqual(out.count('"s" "mine"'), 2)
        self.assertEqual(out.count('"bandage"'), 3)
        self.assertIn('"wirecutters"', out)
        self.assertIn('"smoke" "grenade"', out)
        self.assertIn('"repair_kit" 3 {cell 2 0}', out)
        self.assertNotIn('helmet', out)
        self.assertEqual(refill_human(out, BREED, rules), (out, 0))

    def test_low_magazine_and_empty_reserves_are_separate(self):
        for source in ('filled', 'filling "rifle clip ammo" 8'):
            rules = rules_for('{item "custom" '+source+'}{item "ammo rifle clip" 16}')
            held = '{item "custom" filling "rifle" "clip" "ammo" 3 {cell 0 0}{user "hand_right"}}'
            loot = '{item "helmet" {cell 4 0}{user "head"}}'
            out, cost = refill_human(inventory(held+loot), BREED, rules)
            self.assertEqual(cost, Decimal('0.525'))
            self.assertIn(held.replace(' 3 ', ' 8 '), out)
            self.assertIn(loot, out)
            self.assertEqual(out.count('{item "rifle" "clip" "ammo" 8'), 2)
            self.assertEqual(refill_human(out, BREED, rules), (out, 0))

    def test_reserve_count_includes_loot_and_excludes_alternate_magazines(self):
        rules = rules_for('{item "custom" filled}{item "rifle clip ammo" 8}')
        saved = inventory('{item "custom" filling "other" "ammo" 2 {cell 0 0}}'
                          '{item "rifle" "clip" "ammo" 2 {cell 4 0}}'
                          '{item "rifle" "clip" "ammo" 8 {cell 5 0}}')
        self.assertEqual(refill_human(saved, BREED, rules), (saved, 0))

    def test_budget_buys_partial_block_and_skips_unaffordable_gear(self):
        rules = rules_for('{item "smoke grenade"}{item "rifle clip ammo" 8}', box='1 1')
        out, cost = refill_human(inventory(''), BREED, rules, Decimal('0.126'))
        self.assertEqual(cost, Decimal('0.125'))
        self.assertEqual(out, inventory('{item "rifle" "clip" "ammo" 5 {cell 0 0}}'))
        self.assertEqual(refill_human(out, BREED, rules, Decimal('0.02')), (out, 0))
        filled, cost = refill_human(out, BREED, rules)
        self.assertEqual(cost, Decimal('0.075'))
        self.assertEqual(filled, out.replace(' 5 ', ' 8 '))

    def test_unknown_loot_full_boxes_and_unresolved_overrides_do_not_charge(self):
        rules = rules_for('{item "bandage"}', box='2 1')
        for saved in (inventory('{item "helmet" {cell 0 0}}'),
                      inventory('{item "unknown" {cell 0 0}}'),
                      inventory('{item "helmet" {cell 0 0}{custom}}'),
                      inventory('').replace('{clear}', '')):
            self.assertEqual(refill_human(saved, BREED, rules), (saved, 0))
        self.assertIsNone(refill_human(inventory(''), 'unknown', rules))
