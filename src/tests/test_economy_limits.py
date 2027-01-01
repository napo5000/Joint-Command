"""Tier settings and exact CP admission across the save's numbered slots."""
from decimal import Decimal
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless

from capacity import display_points, online_rules, validate_party, within_cp
from catalog import DC, TIERS, Resources, economy


TIER = """{VeryHigh
    ; {StageCP 500 500 500 500 500}
    {Bots {StageCP 99} {GlobalMaxCP 1} {MP {StartVal 12}}}
    {GlobalMaxCP 10} {GlobalMaxCP 12.375}
    {StageCP 0.3 5.125} {SpecialCP .75} {SellFactor 0.65}
    {Resources
        {MP {WinGain "1:20"} {StartVal 50} {StartVal 100.25}}
        {AP {StartVal 80}} {SP {StartVal 3}} {RP {StartVal 2.5}}
    }
    {ResupplyCost {Vehicles {Weight 7 AP}} {Human {Weight 0.25 AP}}}
}"""


class EconomyLimitTests(TestCase):
    def test_scoped_overrides_and_fractional_caps(self):
        rules = economy(TIER)
        self.assertEqual(rules['start'], dict(mp='100.25', ap='80', sp='3', rp='2.5'))
        self.assertEqual(rules['caps'], [0.3, 5.125])
        self.assertEqual((rules['total'], rules['special']), (12.375, 0.75))
        self.assertEqual((rules['sell'], rules['ammo_rate']), ('0.65', '0.25'))

    def test_partial_resource_override_and_single_stage(self):
        override = """{Resources {MP {StartVal (* 4 900)}}}
                      {GlobalMaxCP (+ 2000 300)} {StageCP (* 4 (+ 59 .5))}
                      {SellFactor (/ 3 5) 0 0 0}"""
        rules = economy(TIER[:-1] + override + '}')
        self.assertEqual(rules['start'], dict(mp='3600', ap='80', sp='3', rp='2.5'))
        self.assertEqual((rules['caps'], rules['total'], rules['sell']), ([238], 2300, '0.6'))

    def test_split_from_team_limits_even_after_sync_and_seat_changes(self):
        rules = dict(economy=economy(TIER))
        for count in (2, 4, 3, 3):
            rules = json.loads(json.dumps(online_rules(rules, count), allow_nan=False))
            limits = rules['economy']
            self.assertEqual(limits['team_cp']['caps'], [0.3, 5.125])
            for stage, cap in ((1, '0.3'), (6, '0.75'), (None, '12.375')):
                exact = Decimal(cap) / count
                self.assertTrue(within_cp(limits, exact, stage))
                self.assertFalse(within_cp(limits, exact + Decimal('0.000001'), stage))
        self.assertEqual(limits['caps'][0], 0.1)
        self.assertEqual(display_points(5.125/4), '1.28125')
        self.assertEqual(display_points(1e-7), '0.0000001')
        self.assertEqual(display_points(1e-7/3), '0.000000033')
        self.assertFalse(within_cp(limits, Decimal('1.7083333333333334'), 2))
        self.assertTrue(within_cp(limits, Decimal('1.7083333333333333'), 2))

    def test_explicit_additional_budget_is_split_returned_and_displayed(self):
        from client import initial_grant, host_budget, planning_save
        from conquest import join,split,Save
        from session import roster,unpack
        from peer_card import amounts
        from debrief import host_report
        import test_conquest
        fixture=test_conquest.TestCommand()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        host,guest=fixture.host,fixture.guest
        rules=dict(economy=economy(TIER[:-1]+' {Resources {Fuel {StartVal (* 4 20)}}}}'),
                   factions={side:dict(units={side+'_tank':dict(cp=0),'scout':dict(cp=0)})
                             for side in ('usa','eng')})
        self.assertEqual(rules['economy']['start']['fuel'],'80')
        host.info.update(fuel='81',name='"Example"')
        grant=initial_grant(host,fixture.root,rules=rules)
        self.assertEqual(grant['fuel'],'41')
        self.assertEqual(Decimal(host_budget(host,grant,fixture.root).info['fuel']),41)
        guest.info.update(fuel='25')
        draft=planning_save(host,guest,rules=rules)
        peer=unpack(roster(draft,None,rules=rules))
        self.assertEqual(amounts(peer.info,rules)['fuel'],'25')
        path=join(host,peer,fixture.root,rules=rules,grant=grant)
        state=path.with_name('commanders.json')
        battle=Save(path)
        self.assertEqual(battle.info['fuel'],'66')
        battle.info.update(playedGames='1',fuel='75')
        returned,other=map(Save,split(battle,state,fixture.root,[]))
        self.assertEqual((returned.info['fuel'],other.info['fuel']),('46','30'))
        self.assertEqual(host_report(json.loads(state.read_text()),returned).gains['fuel'],'5')

    def test_extra_resource_cannot_replace_a_campaign_field(self):
        with self.assertRaisesRegex(ValueError,'Invalid resource name'):
            economy(TIER[:-1]+' {Resources {seed {StartVal 2}}}}')

    def test_short_stage_roster_and_saved_zero_cp_squads(self):
        from ally_roster import groups
        from army_builder import Builder
        from conquest import Army
        unit={'free':dict(cp=0)}
        rules=dict(economy=economy(TIER),ammo={},factions=dict(a=dict(units=unit,tech={},skipped=[])))
        self.assertEqual([s[0] for s in groups([],rules,'a',{},(2,3,4,5))],['I','II'])
        preview=list(groups([('free',4)],rules,'a',{},(2,3,4,5)))
        self.assertEqual(preview[-1][:2],('IV','0/-'))
        army=Army()
        army.rows=[('free',4,' 0x8000')]
        model=Builder(SimpleNamespace(info={'army':'a'},army=army),rules)
        with self.assertRaisesRegex(ValueError,'unavailable stages'):
            model.validate(False)
        with self.assertRaisesRegex(ValueError,'available stage'):
            model.fits('free',4)
        model.move(0,0)
        self.assertEqual(model.army.rows[0][1],0)

    def test_short_arrays_do_not_shift_support_or_allow_free_extra_stages(self):
        units = dict(free=dict(cp=0), plane=dict(sp='1', cp=0.25))
        rules = dict(economy=economy(TIER), factions=dict(a=dict(units=units)))
        def roster(*rows):
            return SimpleNamespace(info=dict(army='a'), army=SimpleNamespace(
                rows=[(name, stage, ' 0x8000') for name, stage in rows]))
        guests = [roster(), roster()]
        validate_party(roster(('free', 2), ('plane', 6)), guests, rules)
        # Saved support is preserved outside joint battles. The split cap
        # applies to new placements in the support preview.
        validate_party(roster(('plane', 6), ('plane', 6)), guests, rules)
        self.assertFalse(within_cp(online_rules(rules, 3)['economy'], 0.5, 6))
        for stage in (3, 4, 5):
            self.assertFalse(within_cp(rules['economy'], 0, stage))
            with self.assertRaisesRegex(ValueError, 'unavailable'):
                validate_party(roster(('free', stage)), guests, rules)

    def test_reject_invalid_or_ambiguous_limits(self):
        for source in ('', '1 2 3 4 5 6', '1 -2', '1 2.3.4', '2 unknown', '0.10000000000000001'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                economy(TIER.replace('0.3 5.125', source))
        for caps in ([], [1]*6, [True], [float('nan')], [float('inf')], [-0.5], ['0.5']):
            with self.subTest(caps=caps), self.assertRaises(ValueError):
                online_rules(dict(economy=dict(caps=caps, total=10)))

    @skipUnless(os.getenv('JC_PARSER_GAME_ROOT'), 'requires local game and Workshop examples')
    def test_installed_tiers_follow_save_priority(self):
        root = Path(os.environ['JC_PARSER_GAME_ROOT'])
        # The first mod in the save is the last mounted layer.
        for stack, total, stage, budgets in (
                (None, 550, 60, [800, 900, 1000, 1200]),
                ('"mod_2830167751" "mod_2537987794"', 2300, 240, [3200, 3600, 4000, 4800]),
                ('"mod_2537987794" "mod_2830167751"', 550, 60, [800, 900, 1000, 1200]),
                ('"mod_3665969499"', 500, 50, [800, 1000, 1200, 2000])):
            files = Resources(root, stack, menu='create')
            try:
                for tier, mp in zip(TIERS, budgets, strict=True):
                    with self.subTest(stack=stack, tier=tier):
                        e = economy(files.text(DC+'resources_'+tier+'.set'))
                        self.assertEqual((e['total'], e['caps'][0], e['start']['mp']), (total, stage, str(mp)))
            finally:
                files.close()
