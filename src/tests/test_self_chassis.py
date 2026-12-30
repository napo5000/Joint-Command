from unittest import TestCase
from types import SimpleNamespace

from catalog import faction_rules
from unit_pricing import UnitTable


class SelfChassisTests(TestCase):
    def units(self, declarations):
        files = SimpleNamespace(files={}, icon=lambda *a, **kw: None)
        table = UnitTable('''
            (define "equipment" {button "vehicles"} {content "*"} {cp %cp}
                {round_multiple 5} {cost %cost})
            (define "defense" ("equipment" cp(2) cost(200)) {not_for_player_sale 1})
        ''' + declarations)
        return faction_rules(files, 'red', table)[0]

    def test_crewless_equipment_and_sale_restrictions(self):
        units = self.units('''
            {"radar" ("equipment" side(red) cp(8) cost(1199))}
            {"hidden" ("defense" side(red))}
            {"restricted" ("equipment" side(red) cp(1) cost(10)) {not_for_sale 1}}
            {"placeholder" ("equipment" side(red) cp(1) cost(10)) {button "infantry"}}
            {"invalid" ("equipment" side(red) cp(1) cost(10)) {content "* mp/red/missing"}}
        ''')
        self.assertEqual(set(units), {'radar'})
        radar = units['radar']
        self.assertEqual((radar['mp'], radar['cp']), ('1200', 8))
        self.assertEqual((radar['vehicles'], radar['crew']), ([(0, 'radar')], []))

    def test_unmanned_squad_charges_referenced_chassis_once(self):
        units = self.units('''
            (define "unmanned" {"%name(%side)" {content "mp/%side/%c1 mp/%side/%c2 %vehicle () "}
                {squad_cost_factor 1} {cost 0} {button "inf1"}})
            {"carrier" ("equipment" side(red) cp(9) cost(120)) {not_for_player_sale 1}}
            ("unmanned" side(red) name(drone) c1(pilot:0) c2(driver:0) vehicle(carrier))
            ("unmanned" side(red) name(broken) c1(pilot:0) c2(driver:0) vehicle(missing))
        ''')
        self.assertEqual(set(units), {'drone(red)'})
        drone = units['drone(red)']
        self.assertEqual((drone['mp'], drone['cp']), ('120', 9))
        self.assertEqual((drone['vehicles'], drone['crew']), ([(0, 'carrier')], []))

    def test_self_chassis_airstrike_uses_support_currency(self):
        units = self.units('''
            (define "transport" {content "* ( mp/%side/pilot:5 mp/%side/driver:3 )"} {cp 5})
            {"drop" ("transport" side(red)) {cost_sp 12} {action "airstrike:drop"}}
            {"broken" ("transport" side(red)) {cost_sp 12}}
        ''')
        self.assertEqual(set(units), {'drop'})
        drop = units['drop']
        self.assertEqual((drop['sp'], drop['mp'], drop['cp']), ('12', '0', 5))
        self.assertEqual((drop['vehicles'], drop['crew']), ([[0, 'drop']], []))
