from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase

from capacity import online_rules, validate_pair, host_warning
from conquest import join


def army(side, *rows):
    roster = [(key, stage, ' 0x8000') for key, stage in rows]
    return SimpleNamespace(info=dict(army=side, enemyArmy='ger'),
                           army=SimpleNamespace(rows=roster))


class CapacityTests(TestCase):
    def setUp(self):
        units = {str(cost): dict(cp=cost) for cost in (1, 25, 30, 40, 50, 60, 70)}
        units['support'] = dict(cp=1, sp='2')
        self.rules = dict(economy=dict(caps=[60, 80, 100, 120, 140], total=550,
                                       start=dict(mp='1000'), sell='0.8'),
                          factions=dict(usa=dict(units=dict(units, tank=dict(cp=30))),
                                        eng=dict(units=dict(units, tank=dict(cp=31)))),
                          mods='test', ammo={})
        self.host = army('usa', ('1', 1))
        self.guest = army('eng', ('1', 1))
        self.full = [('30', 1), ('40', 2), ('50', 3), ('60', 4), ('70', 5), ('25', 0)]

    def test_saved_host_conflicts_before_ally_ready(self):
        host=army('usa',('30',1),('1',1))
        host.info.update(mp='6',rp='1')
        warning=host_warning(host,self.rules,dict(mp='413',rp='3'))
        for part in ('31/30 CP','Short 407 MP','Short 2 RP'):
            self.assertIn(part,warning)
        self.assertFalse(host_warning(self.host,self.rules,None))

    def test_saved_vehicle_outside_research_grid(self):
        rules=dict(self.rules,host_cp={'usa':{'kfz70':1},'eng':{'kfz70':1}})
        host=army('usa',('kfz70',1))
        validate_pair(host,self.guest,rules)
        self.assertFalse(host_warning(host,rules,None))
        with self.assertRaisesRegex(ValueError,'31 CP'):
            validate_pair(army('usa',('30',1),('kfz70',1)),self.guest,rules)
        with self.assertRaisesRegex(ValueError,'unknown CP'):
            validate_pair(host,army('eng',('kfz70',1)),rules)

    def test_online_catalog_only_changes_personal_limits(self):
        before = deepcopy(self.rules)
        online = online_rules(self.rules)
        expected = deepcopy(before)
        expected['economy'].update(caps=[30, 40, 50, 60, 70], total=275,
                                   team_cp=dict(caps=[60, 80, 100, 120, 140], total=550))
        self.assertEqual(online, expected)
        self.assertEqual(online_rules(online), expected)
        self.assertEqual(self.rules, before)

    def test_custom_limits_and_odd_remainders_are_shared_equally(self):
        self.rules['economy'].update(caps=[51,75,100,125,199],total=401,special=33)
        online=online_rules(self.rules)
        self.assertEqual(online['economy']['caps'],[26,38,50,63,100])
        self.assertEqual(online['economy']['total'],201)
        self.assertEqual(online['economy']['special'],17)
        self.assertEqual(online_rules(online),online)
        for rules in (self.rules,online):
            validate_pair(army('usa',('25',1),('1',1)),army('eng',('1',1),('70',0),('70',0),('60',0)),rules)
            with self.assertRaisesRegex(ValueError,'Host stage I.*26 CP'):
                validate_pair(army('usa',('25',1),('1',1),('1',1)),self.guest,rules)
            validate_pair(self.host,army('eng',('1',1),('1',0),('70',0),('70',0),('60',0)),rules)

    def test_shares_use_the_party_count(self):
        self.rules['economy'].update(caps=[90,120,150,180,240],total=900)
        divided=online_rules(self.rules,3)['economy']
        self.assertEqual(divided['caps'],[30,40,50,60,80])
        self.assertEqual(divided['total'],300)

    def test_exact_caps_for_both_players_and_no_borrowing(self):
        validate_pair(army('usa', *self.full), army('eng', *self.full), self.rules)
        for stage, cap in enumerate((30, 40, 50, 60, 70), 1):
            for player in ('Host', 'Ally'):
                with self.subTest(stage=stage, player=player):
                    rows = [(str(cap), stage), ('1', stage)]
                    host = army('usa', *rows) if player=='Host' else self.host
                    ally = army('eng', *rows) if player=='Ally' else self.guest
                    with self.assertRaisesRegex(ValueError, f'{player} stage .*{cap+1} CP.*{cap} CP'):
                        validate_pair(host, ally, self.rules)

    def test_only_numbered_stages_count_against_deployment_total(self):
        rows = self.full + [('70', 0)]*10 + [('support', 6)]
        host,guest = army('usa', *rows),army('eng', *rows)
        self.rules['economy']['total']=500
        self.assertFalse(host_warning(host,self.rules,None))
        validate_pair(host,guest,self.rules)
        self.rules['economy']['total']=498
        self.rules['factions']['usa']['units']['officer']=dict(cp=-5,command_bonus=5)
        with self.assertRaisesRegex(ValueError, 'Host deployed army.*250 CP.*249 CP'):
            validate_pair(army('usa',*rows,('officer',0)),self.guest,self.rules)
        with self.assertRaisesRegex(ValueError, 'Ally deployed army.*250 CP.*249 CP'):
            validate_pair(self.host,guest,self.rules)

    def test_unpriced_capture_must_stay_in_reserve(self):
        validate_pair(army('usa', *self.full, ('capture', 0)), self.guest, self.rules)
        with self.assertRaisesRegex(ValueError, 'Ally stage III.*unknown CP.*capture.*reserve'):
            validate_pair(self.host, army('eng', ('capture', 3)), self.rules)
        with self.assertRaisesRegex(ValueError, 'Host stage I.*31 CP'):
            validate_pair(army('usa', ('capture', 0), ('30', 1), ('1', 1)), self.guest, self.rules)

    def test_join_enforces_each_factions_costs_before_writing(self):
        with self.assertRaisesRegex(ValueError, 'Ally stage I.*31 CP'):
            join(army('usa', ('tank', 1)), army('eng', ('tank', 1)), None, rules=self.rules)

    def test_missing_or_negative_cost_cannot_offset_another_unit(self):
        for invalid in ({}, dict(cp=-1)):
            self.rules['factions']['usa']['units']['bad'] = invalid
            with self.assertRaisesRegex(ValueError, 'Host unit bad.*invalid CP'):
                validate_pair(army('usa', ('bad', 1), ('30', 1), ('1', 1)), self.guest, self.rules)
