"""Magazine capacity is independent of the amount carried in reserve."""
from types import SimpleNamespace
from unittest import TestCase

from weapon_fill import weapon_targets


def mounted(entries):
    return SimpleNamespace(files={k: (layer,) for k, (layer, _) in entries.items()},
                           read=lambda key: entries[key][1].encode())


class WeaponFillTests(TestCase):
    def test_tripod_defaults_and_modded_weapon_overrides(self):
        src = '''{extender "inventory" {box {item "ammo heavy" 500}}}
                 {Weaponry {place "mgun" {type "main"} {weapon "browning" filled}}}'''
        base = {'set/stuff/mgun/browning': (0, '{from "pattern hmgun" {filling "heavy" 100}}')}
        weights = {'heavy ammo': '1', 'large ammo': '0.75'}
        first = weapon_targets(mounted(base), src, weights)
        self.assertEqual(first[''], ['browning', 'heavy ammo', 100, '1'])
        self.assertEqual(first['mgun'], first[''])
        override = {'set/stuff/mod/browning.weapon': (1, '{from "modgun"}'),
                    'set/stuff/mod/modgun': (1, '{from "pattern big"}'),
                    'set/stuff/mod/big.pattern': (1, '{filling "ammo large" 80} ; {filling "heavy" 1}')}
        self.assertEqual(weapon_targets(mounted(base | override), src, weights)[''],
                         ['browning', 'large ammo', 80, '0.75'])

    def test_explicit_vehicle_load_takes_precedence_over_weapon_capacity(self):
        src = '''{extender "inventory" {box {item "ammo mgun belt ap" 4800}}}
                 {Weaponry ("restore_ik_time") {place "mgun" {Barrels 2}
                  {weapon "MG34" filling "mgun belt ap" 300} ("abm_mgun")}}'''
        vfs = mounted({'set/stuff/mgun/mg34': (0, '{filling "mgun" 150}')})
        weights = {'mgun ammo': '1', 'mgun belt ap ammo': '0.333'}
        self.assertEqual(weapon_targets(vfs, src, weights)[''],
                         ['mg34', 'mgun belt ap ammo', 300, '0.333'])

    def test_named_places_and_specific_belt_for_generic_calibre(self):
        src = '''{extender "inventory" {box {item "ammo mg belt" 4950}}}
                 {Weaponry {place "gun" {weapon "SA35" filling "shell apc ammo" 1}}
                  {place "mgun2" {weapon "mac" filled}} {place "mgun" {weapon "vision"}}}'''
        vfs = mounted({'set/stuff/mgun/mac': (1, '{filling "mg" 150}')})
        weights = {'mg belt ammo': '0.333', 'shell apc ammo': '100'}
        expected = {'gun': ['sa35', 'shell apc ammo', 1, '100'],
                    'mgun2': ['mac', 'mg belt ammo', 150, '0.333']}
        self.assertEqual(weapon_targets(vfs, src, weights), expected)
        other = src.replace('4950}', '4950}{item "mg drum ammo" 75}')
        self.assertEqual(weapon_targets(vfs, other, weights), {'gun': expected['gun']})

    def test_unsafe_and_unpriced_loads_are_ignored(self):
        vfs = mounted({'set/stuff/mgun/mg': (1, '{from "parent" {filling "round"}}'),
                       'set/stuff/mgun/parent': (0, '{filling "round" 15}'),
                       'set/stuff/mgun/cycle': (0, '{from "cycle"}')})
        place = '{place "gun" {weapon "mg" filling "round" 1}}'
        for src in ('{Weaponry ' + place, '{Weaponry ' + place * 2 + '}',
                    '{Weaponry {place "mgun" {weapon "cycle" filled}}}',
                    '{Weaponry {place "mgun" {weapon "mg" filled}}}',
                    '{Weaponry {place "mgun" {weapon "mg" filling "unpriced" 1}}}',
                    '{Weaponry {place "mgun" {weapon "mg" filling "round" 0}}}',
                    '{extender "inventory" {weapon "mg" {mask "mountable"}}}'
                    '{Weaponry {place "mgun" {type "main"}}}'):
            with self.subTest(src=src):
                self.assertEqual(weapon_targets(vfs, src, {'round ammo': '1'}), {})
