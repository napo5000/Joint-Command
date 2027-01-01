"""Vehicle reserve ammunition in definitions with mounted weapons."""
from decimal import Decimal
from types import SimpleNamespace
import unittest

from conquest import Army
from maintenance import maintenance_catalog, resupply


DEFINITION = """
    (include "/properties/car.ext")
    {extender "inventory"
        {weapon "mgun" {mask "mountable"}}
        {box
            {item "mgun_ger doubledrum ap ammo" 2010}
            {item "mg34_doubledrum" filling "mgun_ger doubledrum ap ammo" 75 {user "mgun"}}
        }
    }
"""


def catalog_for(definition):
    files = {
        'set/stuff/mgun_ger.doubledrum.ap.ammo': '{bullet {inventory {weight 1.33}{size 3 1}}}',
        'properties/car.ext': '{extender "inventory" {box {Size 9 10}} {weapon "mg" {mask "heavy"}}}',
        'entity/-vehicle/car.def': definition,
    }
    vfs = SimpleNamespace(files={key: (1,) for key in files}, read=lambda key: files[key].encode())
    rules = {}
    maintenance_catalog(vfs, SimpleNamespace(chassis={}), rules,
                        '{ResupplyCost {Vehicles {Weight 1 AP}}}', {'car'})
    return rules


class VehicleLoadoutTests(unittest.TestCase):
    def test_mounted_weapon_and_reserve_stack(self):
        rules = catalog_for(DEFINITION)
        self.assertEqual(rules['vehicle_boxes']['car'], [9, 10])
        self.assertEqual(rules['vehicle_ammo']['car'], {'mgun_ger doubledrum ap ammo': [2010, '1.33']})
        army = Army()
        army.rows = [('captured', 1, ' 0x9c00')]
        inventory = ('{Inventory 0x9c00 {box {clear}{item "can" {cell 0 0}}'
                     '{item "mgun_ger" "doubledrum" "ap" "ammo" 1710 {cell 6 0}}'
                     '{item "mg34_doubledrum" filling "mgun_ger" "doubledrum" "ap" "ammo" 75'
                     ' {cell 0 3}{user "mgun"}}}}')
        army.parts = ['{Entity "car" 0x9c00 {CapturedByUser}}', inventory]
        cost, parts = resupply(army, [0], rules, {})
        self.assertEqual(cost, Decimal('0.399'))
        self.assertEqual(parts[1], inventory.replace('1710', '2010'))
        army.parts = parts
        self.assertEqual(resupply(army, [0], rules, {}, allow_empty=True), (0, parts))

    def test_only_direct_box_fields_define_reserves_and_dimensions(self):
        definition = DEFINITION.replace('{box', '''{Box {Size 4 6}
            {attachment {label "brace } in string"} {size 1 1}
                {item "mgun_ger doubledrum ap ammo" 15}}''')
        rules = catalog_for(definition)
        self.assertEqual(rules['vehicle_boxes']['car'], [4, 6])
        self.assertEqual(rules['vehicle_ammo']['car'], {'mgun_ger doubledrum ap ammo': [2010, '1.33']})

    def test_ambiguous_and_incomplete_definitions_are_skipped(self):
        for definition in (DEFINITION * 2, DEFINITION.replace('{box', '{box}{box'),
                           DEFINITION.rstrip()[:-1],
                           DEFINITION.replace('{box', '{box {item "ammo mgun_ger doubledrum ap" 200}')):
            with self.subTest(definition=definition):
                rules = catalog_for(definition)
                self.assertNotIn('car', rules['vehicle_ammo'])
                self.assertNotIn('car', rules['vehicle_boxes'])
