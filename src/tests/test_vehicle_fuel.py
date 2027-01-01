"""Fuel extraction and save edits without any installed game or profile."""
from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase

from maintenance import ENTITY
from vehicle_fuel import fuel_capacity, refuel


def mounted(files):
    return SimpleNamespace(files=files, read=files.__getitem__)


class VehicleFuelTests(TestCase):
    def test_mobility_volume_and_zero_overrides(self):
        vfs = mounted({})
        src = '''{Chassis "wheel" ("mobility_car" speed(65)
                 fuel(145.5) type(fuel) range(180))}'''
        self.assertEqual(fuel_capacity(vfs, src), '145.5')
        self.assertEqual(fuel_capacity(vfs, src + '{FuelBag {volume 95} {remain 60}}'), '95')
        self.assertIsNone(fuel_capacity(vfs, src + '{FuelBag {volume 0}}'))
        self.assertIsNone(fuel_capacity(vfs, '{Component "fuel1" {Health 70}}'))
        self.assertIsNone(fuel_capacity(vfs, '("mobility_btr" fuel(110)'))

    def test_relative_includes_inherit_and_mount_overrides_win(self):
        path = '-vehicle/car/'
        base = {path + 'truck.inc': b'(include "../shared.inc")',
                '-vehicle/shared.inc': b'{Chassis ("mobility_car" fuel(145))}'}
        archive = SimpleNamespace(NameToInfo=base, read=base.__getitem__)
        src = '(include "truck.inc")'
        entry = path + 'truck.def'
        self.assertEqual(fuel_capacity(mounted({}), src, entry, archive), '145')
        vfs = mounted({'entity/-vehicle/shared.inc':
                       b'(include "car/truck.inc") ("mobility_car" fuel(210)) ; fuel(33)'})
        self.assertEqual(fuel_capacity(vfs, src, entry, archive), '210')
        self.assertEqual(fuel_capacity(vfs, src + ' ("mobility_mod" fuel(250))',
                                      'entity/' + entry, archive), '250')

    def test_full_and_partial_fills_only_edit_the_chassis(self):
        part = '''{Entity "armoredcar" 0x9c00 {Extender "extra" {FuelBag {Remain 76.3229}}}
                  {Chassis {Broken} {FuelBag {Remain 76.3229} {rate 12}}} {Score 12}}'''
        owner = ENTITY.match(part)
        missing = []

        def buy(amount):
            missing.append(amount)
            return min(amount, Decimal('2.5'))

        partial = refuel(part, owner, '110', buy)
        self.assertEqual(missing, [Decimal('33.6771')])
        self.assertEqual(partial, part.replace('76.3229} {rate', '78.8229} {rate'))
        full = refuel(partial, owner, '110', lambda amount: amount)
        self.assertEqual(full, part.replace('76.3229} {rate', '110} {rate'))
        self.assertEqual(refuel(full, owner, '110', self.fail), full)
        self.assertEqual(refuel(part, owner, '110', lambda amount: 0), part)

    def test_do_not_bill_default_or_ambiguous_levels(self):
        for chassis in ('', '{Broken}', '{FuelBag {Remain 110.1}}',
                        '{FuelBag {Remain 5} {Remain 3}}', '{FuelBag {Remain unknown}}',
                        '{FuelBag {Remain 3}} {FuelBag {Remain 4}}'):
            part = '{Entity "tank" 0x9000 {Chassis ' + chassis + '}}'
            with self.subTest(chassis=chassis):
                self.assertEqual(refuel(part, ENTITY.match(part), '110', self.fail), part)
