"""Price parser regressions modelled on mounted multiplayer and Conquest rosters."""
from decimal import Decimal
import os
from pathlib import Path
from unittest import TestCase, skipUnless

from unit_pricing import UnitTable, _number


class UnitPricingTests(TestCase):
    def test_aeternum_style_artillery_wrapper_and_nested_arguments(self):
        table = UnitTable("""
            (define "basic_cannon_param"
                {score (* 2.0 %sc)} {cw (* 2.0 %cw)} {cp (* 0.75 %cp)})
            {"gun" ("basic_cannon_param" sc((+ 1 2)) cw((/ 3 2)) cp((* 2 3)))}
            (define "art_basic"
                {"%name(%side)" {charge {delay 60} {interval 60}}
                    {content "%c1 ( mp/%side/artilleryman:%crew )"}
                    {cost %cost} {info %c1} %d})
            (define "art_gun" ("art_basic" name(gun_team) side(%side) c1(gun)
                crew(2) cost((+ %base (* %extra 2))) d(%fields)))
            ("art_gun" side(aus_18) base(30) extra((/ (- 15 5) 4))
                fields({doctrine doc_inf_bas} {squad_cost_factor 0.5}))
        """)
        self.assertEqual(table.chassis['gun'], (0, Decimal('4.5')))
        self.assertEqual(_number(table.metadata['gun']['score']), 6)
        self.assertEqual(_number(table.metadata['gun']['cw']), 3)
        unit, = table.units
        self.assertEqual(unit.name, 'gun_team(aus_18)')
        self.assertEqual(unit.content, 'gun ( mp/aus_18/artilleryman:2 )')
        self.assertEqual(unit.price.base, 35)
        self.assertEqual(unit.price.total([(Decimal('8'), 2)]), 43)
        self.assertEqual(table.metadata[unit.name]['info'], 'gun')

    def test_variants_keep_separate_fields_and_order(self):
        table = UnitTable("""
            (define "defaults" {cost 4} {cp %weight})
            (define "teams"
                {"light(%side2)" ("defaults" weight(1)) {content "mp/%side2/rifle"}
                    {charge {nested {nested {cost 999} {cp 99}}}}}
                {"heavy(%side2)" ("defaults" weight(2)) {content "mp/%side2/mg"}
                    %override {cp (+ 1 2)}})
            ("teams" side2(pol) coalition(enus) override({cost 10} {cp 8}))
        """)
        self.assertEqual([(u.name, u.args['side'], u.content, u.price.base, u.cp)
                          for u in table.units], [
            ('light(pol)', 'pol', 'mp/pol/rifle', 4, 1),
            ('heavy(pol)', 'pol', 'mp/pol/mg', 10, 3),
        ])

    def test_wrapper_overrides_after_named_declaration(self):
        table = UnitTable("""
            (define "team" {"%name(%side)" {cost 5} {content "mp/%side/man"}})
            (define "premium" {cp 2} ("team" name(rifles) side(%side)) {cost %price})
            ("premium" side(red) price((* 2 5)))
        """)
        unit, = table.units
        self.assertEqual((unit.name, unit.price.base, unit.cp), ('rifles(red)', 10, 2))

    def test_invalid_expressions_do_not_make_members_free(self):
        for value in ('(+ 2 3 4)', '(/ 5 (- 1 1))', '(* 2 %missing)', '(+ 1-2)',
                      '(+ 1 2) junk', '(* 1 2', '(+ 1 '*33+'2'+')'*33):
            with self.subTest(value=value):
                table = UnitTable('{"mp/side/test" {cost '+value+'}}')
                self.assertIsNone(table.soldiers['mp/side/test'])

    def test_circular_template_and_unclosed_call(self):
        with self.assertRaisesRegex(ValueError, 'Circular'):
            UnitTable('(define "a" ("b")) (define "b" ("a")) ("a")')
        with self.assertRaisesRegex(ValueError, 'Unclosed'):
            UnitTable('("a" cost((* 2 3))')

    @skipUnless(os.getenv('JC_PARSER_GAME_ROOT'), 'requires installed Aeternum')
    def test_installed_aeternum(self):
        from catalog import Resources, faction_rules
        files = Resources(Path(os.environ['JC_PARSER_GAME_ROOT']), '"mod_3865760019"', menu='create')
        self.addCleanup(files.close)
        table = UnitTable(files.text('set/multiplayer/units/common.set'))
        self.assertEqual(table.chassis['hb_bow_light'], (0, Decimal('0.5')))
        units = {u.name: u for u in table.units}
        limber = units['limber_ammo_inf(aus_18)']
        self.assertEqual(limber.price.base, 30)
        self.assertEqual(limber.content.split(),
                         'horse ( mp/aus_18/artilleryman:1 ) limber_inf ( mp/aus_18/artilleryman:2 )'.split())
        self.assertEqual(units['officer(aus_18)'].args['d'], '{doctrine doc_inf_bas}')
        french, _ = faction_rules(files, 'france', table)
        self.assertEqual(french['line_inf_ind(france)']['mp'], '149')
