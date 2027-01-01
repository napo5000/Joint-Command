"""Vehicle state that must survive a quote, save export and the next service."""
from decimal import Decimal
from unittest import TestCase

from maintenance import finish_repairs, repair_parts, resupply
import test_maintenance as fixture
from test_resupply_action import editor


class RepairStateTests(TestCase):
    def setUp(self):
        self.p = editor(fixture.MaintenanceTests())
        self.b = self.p.model

    def test_release_paid_component_locks_only(self):
        a = self.b.army
        a.parts[0] = ('{Entity "gun" 0x8000 {Chassis {Broken}{FuelBag {Remain 68}}}'
                      '{Placer {State "driver" {Disable}}{State "seat1" {Disable}}}'
                      '{Volume "detail15" {disabled}}{Able "-select"}' + fixture.BODY +
                      '{Component "final_drive" {State broken} {Health 0}}'
                      '{Armor {wounds {damage "body" 1 1}{damage "other" 2 2}}}}')
        a.parts.append('{Tags "jc_abc" "_user" "body_break" "deactivated" "death_counter_2" '
                       '"final_drive_broken" "broken_final_drive" "turret_stopped_by_body" 0x8000}')
        before = a.text()
        cost, parts = repair_parts(a, [0], self.b.economy)
        self.assertEqual(cost, (Decimal('75.6'), Decimal('3.6')))
        self.assertEqual(a.text(), before)
        self.assertEqual(parts[-1], '{Tags "jc_abc" "_user" 0x8000}')
        for tok in ('{FuelBag {Remain 68}}', '{State "seat1" {Disable}}',
                    '{Volume "detail15" {disabled}}', '{damage "other" 2 2}'):
            self.assertIn(tok, parts[0])
        for tok in ('"driver"', '"-select"', '{Broken}', '{damage "body"'):
            self.assertNotIn(tok, parts[0])
        self.assertEqual(finish_repairs(parts.copy()), parts)

    def test_unpaid_and_destroyed_parts_keep_their_locks(self):
        a = self.b.army
        a.parts[0] = ('{Entity "gun" 0x8000 {Chassis {Broken}}' +
                      fixture.BODY + fixture.TRACK + fixture.KEEP + '}')
        a.parts.append('{Tags "trackleft_broken" "body_break" "shield_broken" "deactivated" 0x8000}')
        _, parts = repair_parts(a, [0], self.b.economy, budgets=(18, 2))
        self.assertEqual(parts[-1], '{Tags "body_break" "shield_broken" "deactivated" 0x8000}')
        self.assertIn('{Broken}', parts[0])
        self.assertIn(fixture.BODY, parts[0])
        self.assertEqual(finish_repairs(parts.copy()), parts)

    def test_export_clears_legacy_transmission_flag(self):
        parts = ['{Entity "car" 0x90 {Chassis {Broken}}}',
                 '{Tags "_user" "transmission_broken" 0x90}']
        clean = finish_repairs(parts)
        self.assertNotIn('{Broken}', clean[0])
        self.assertEqual(clean[1], '{Tags "_user" 0x90}')

    def test_reload_belt_then_refill_empty_store_without_overlapping_gear(self):
        a = self.b.army
        a.parts[0] = '{Entity "gun" 0x8000 {Weaponry {State {Bullets 0}}}}'
        a.parts[2] = '{Inventory 0x8000 {box {clear}{item "repair_kit" {cell 0 0}}}}'
        rules = dict(self.b.economy, vehicle_ammo_rate='1', vehicle_boxes={'gun': [6, 2]},
                     vehicle_weapons={'gun': {'': ['gun', 'belt ammo', 100, '1']}},
                     vehicle_ammo={'gun': {'belt ammo': [500, '1']}},
                     ammo_sizes={'repair_kit': [3, 2], 'belt ammo': [3, 2]})
        cost, a.parts = resupply(a, [0], rules, {}, budget=Decimal('0.223'))
        self.assertEqual(cost, Decimal('0.223'))
        self.assertIn('{Bullets 100}', a.parts[0])
        self.assertIn('"ammo" 123 {cell 3 0}', a.parts[2])
        cost, a.parts = resupply(a, [0], rules, {})
        self.assertEqual(cost, Decimal('0.377'))
        self.assertIn('"ammo" 500 {cell 3 0}', a.parts[2])
        self.assertEqual(resupply(a, [0], rules, {}, allow_empty=True), (0, a.parts))

    def test_wear_only_is_free_and_undoable(self):
        b, p = self.b, self.p
        b.army.rows = [('unit', 1, ' 0x8000')]
        b.army.parts = ['{Entity "gun" 0x8000 {Component "gun" {Health 118.345}}'
                        '{Component "body" {Health 69.75} {HealthBroken 73.52}}}']
        before = b.army.text(), b.info.copy()
        p.supply_button(False)
        _, fn, active, prices = p.command.call_args.args
        self.assertTrue(active)
        self.assertEqual(prices[0][0], '0')
        fn()
        self.assertNotIn('{Component', b.army.text())
        self.assertEqual(b.info, before[1])
        p.supply_button(False)
        self.assertFalse(p.command.call_args.args[2])
        b.undo()
        self.assertEqual(b.army.text(), before[0])
