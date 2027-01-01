"""Campaign supply meters are separate from ammunition stacks and chassis fuel."""
from contextlib import closing
from decimal import Decimal
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from zipfile import ZipFile

from vehicle_supplies import SupplyCatalog, refill_meters


TIER = '{Standard {ResupplyCost {Human {Mechanic 0.25 AP}} {Vehicles {Resupply 0.15 AP}}}}'
TRAILER = '{Entity "trailer" 0x8000 {Extender "supply_zone" {enabled} {current 149}}}'
ENGINEER = ('{Human "mp/test/builder" 0x8001 {Health {current 5.5}}'
            '{Extender "resources" {Resources {current 5.5}}}}')
IDS = {'0x8000', '0x8001'}


class MeterTests(unittest.TestCase):
    def setUp(self):
        files = {
            'properties/human.ext': '{extender "resources" {Resources {max 10} {current 10}}}',
            'properties/resupply.inc': '''(define "supply"
                {extender "supply_zone" {resupply {item "kit" 1 {value 5}}} {limit %supply}})''',
        }
        vfs = SimpleNamespace(files=files, read=lambda key: files[key].encode())
        self.rules = {}
        self.catalog = SupplyCatalog(vfs, None, self.rules, TIER)
        self.catalog.add_vehicle('trailer', '(include "/properties/resupply.inc") ("supply" supply(500))')

    def test_round_trip_restores_only_selected_meters_once(self):
        original = [TRAILER, ENGINEER]
        cost, out = refill_meters(original, IDS, self.rules)
        self.assertEqual(original, [TRAILER, ENGINEER])
        self.assertEqual(cost, Decimal('53.775'))
        self.assertEqual(out[0], TRAILER.replace('149', '500'))
        self.assertEqual(out[1], ENGINEER.replace('Resources {current 5.5}', 'Resources {current 10}'))
        self.assertEqual(refill_meters(out, IDS, self.rules), (0, out))
        cost, out = refill_meters(original, {'0x8001'}, self.rules)
        self.assertEqual((cost, out[0]), (Decimal('1.125'), TRAILER))

    def test_partial_and_zero_budget_do_not_overcharge(self):
        cost, out = refill_meters([TRAILER, ENGINEER], IDS, self.rules, budget=Decimal('0.44'))
        self.assertEqual(cost, Decimal('0.30'))
        self.assertEqual(out, [TRAILER.replace('149', '151'), ENGINEER])
        self.assertEqual(refill_meters(out, IDS, self.rules, budget=0), (0, out))

    def test_custom_and_ambiguous_definitions(self):
        for key, src in {
            'custom': '{extender "supply_zone" {limit 73}}',
            'endless': '{extender "supply_zone" {limit 0}}',
            'malformed': '{extender "supply_zone" {limit 70}',
            'ambiguous': '{extender "supply_zone" {limit 60} {limit 70}}',
            'unresolved': '(include "/properties/resupply.inc") ("supply")',
        }.items():
            self.catalog.add_vehicle(key, src)
        self.assertEqual(self.rules['supply_meters']['limits'], {'trailer': 500, 'custom': 73})
        duplicate = TRAILER.replace('{enabled}', '{current 23}')
        full = TRAILER.replace('149', '600')
        self.assertEqual(refill_meters([duplicate, full], IDS, self.rules), (0, [duplicate, full]))

    def test_no_unpriced_or_unrelated_refills(self):
        rules = {}
        catalog = SupplyCatalog(SimpleNamespace(files={}), None, rules, TIER.replace('0.15 AP', '0.2 SP'))
        catalog.add_vehicle('trailer', '{extender "supply_zone" {limit 500}}')
        self.assertEqual(refill_meters([TRAILER], IDS, rules), (0, [TRAILER]))
        other = TRAILER.replace('supply_zone', 'custom')
        self.assertEqual(refill_meters([other], IDS, self.rules), (0, [other]))

    @unittest.skipUnless(os.environ.get('JC_PARSER_GAME_ROOT'), 'requires installed MACE and Infantry Rebalanced')
    def test_active_workshop_stack(self):
        from catalog import Resources
        from mod_stack import save_stack
        game = Path(os.environ['JC_PARSER_GAME_ROOT'])
        mods = save_stack('"mod_2905667604:0" "mod_3728547582:0"')
        rules = {}
        with (closing(Resources(game, mods)) as vfs,
              ZipFile(game/'resource/properties.pak') as properties,
              ZipFile(game/'resource/entity/-vehicle.pak') as vehicles):
            catalog = SupplyCatalog(vfs, properties, rules, vfs.text('set/dynamic_campaign/resources_standard.set'))
            for name in ('ammo_trailer_usa', 'blitz3_6_engineering', 'bedford_oyd_art_ammo', 'inf_crate_eng'):
                suffix = '/' + name + '.def'
                override = next((k for k in vfs.files if k.endswith(suffix)), None)
                raw = vfs.read(override) if override else vehicles.read(next(
                    k for k in vehicles.namelist() if k.lower().endswith(suffix)))
                catalog.add_vehicle(name, raw.decode('latin1'))
        self.assertEqual(rules['supply_meters'], {
            'limits': {'ammo_trailer_usa': 500, 'blitz3_6_engineering': 500,
                       'bedford_oyd_art_ammo': 1000, 'inf_crate_eng': 250},
            'mechanic': '0.25', 'resupply': '0.15', 'human_max': '10'})
