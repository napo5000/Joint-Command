from decimal import Decimal
import json
from types import SimpleNamespace
from unittest import TestCase

from ally_roster import groups
from army_builder import Builder
from capacity import display_cp, online_rules, validate_pair, validate_party
from conquest import Army
from squad_share import send, event
from test_debrief import trophy
import test_squad_share


class FractionalCPTests(TestCase):
    def setUp(self):
        self.units = {'soldier': dict(cp=1.225), 'small': dict(cp=0.1),
                      'tiny': dict(cp=0.0001), 'leader': dict(cp=-0.1, command_bonus=0.1)}
        self.rules = dict(economy=dict(total=10, caps=[10]*5, special=1), ammo={},
                          factions=dict(a=dict(units=self.units, tech={}, skipped=[])))

    def roster(self, *names):
        army = Army()
        army.rows = [(name, 1, ' '+hex(0x8000+i)) for i,name in enumerate(names)]
        return SimpleNamespace(info=dict(army='a'), army=army)

    def test_json_round_trip_exact_limit_and_display(self):
        rules = json.loads(json.dumps(online_rules(self.rules)))
        host = self.roster(*(['soldier']*4+['small']))
        guest = self.roster(*(['small']*50))
        validate_pair(host, guest, rules)
        for save in (host, guest):
            b = Builder(save, rules)
            self.assertEqual(b.used(1), Decimal('5'))
            self.assertEqual(next(groups([(k,s) for k,s,_ in b.army.rows],rules,'a',{}))[1], '5/5')
            with self.assertRaisesRegex(ValueError, 'Stage CP'):
                b.fits('tiny',1)
            with self.assertRaisesRegex(ValueError, 'Army CP'):
                b.fits('tiny',0)
        host.army.rows.append(('tiny',1,' 0xff01'))
        with self.assertRaisesRegex(ValueError, r'uses 5\.0001 CP'):
            validate_pair(host,guest,rules)
        host.army.rows[-1] = ('tiny',0,' 0xff01')
        with self.assertRaisesRegex(ValueError, r'army uses 5\.0001 CP'):
            validate_pair(host,guest,rules)
        self.assertEqual(display_cp(1e-7),'0.0000001')
        self.assertEqual(display_cp(1.225),'1.225')

    def test_validation_and_bonus(self):
        for invalid in (True, '1.225', None, float('nan'), float('inf'), -0.1):
            self.units['bad'] = dict(cp=invalid)
            with self.subTest(cp=invalid), self.assertRaisesRegex(ValueError,'invalid CP'):
                validate_pair(self.roster('bad'),self.roster(),self.rules)
        self.assertEqual(Builder(self.roster('leader','small'),self.rules).used(),0)
        validate_pair(self.roster('leader','small'),self.roster(),self.rules)

    def test_three_commanders_can_use_the_whole_rounded_share(self):
        rules=online_rules(self.rules,3)
        self.units['full'] = dict(cp=4)
        full=self.roster('full')
        validate_party(full,[full,full],rules)
        self.assertEqual(Builder(full,rules).used(1),4)
        with self.assertRaisesRegex(ValueError,'stage I'):
            validate_party(self.roster('full','tiny'),[full,full],rules)

    def test_support_and_host_only_prices(self):
        self.units['support'] = dict(cp=0.1, sp='1')
        b = Builder(self.roster(),online_rules(self.rules),testing=True)
        b.army.rows = [('support',6,' 0x8001')]*9
        b.fits('support',6)
        b.army.rows.append(('support',6,' 0x8002'))
        with self.assertRaisesRegex(ValueError,'Support CP'):
            b.fits('support',6)
        self.rules['host_cp'] = {'a':{'saved':1.225}}
        validate_pair(self.roster('saved'),self.roster(),self.rules)

    def test_deployment_and_delivery_charge_only_the_selected_card(self):
        fixture = test_squad_share.SquadTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        a,b = fixture.a,fixture.b
        src,dst = a.planner.model,b.planner.model
        fixture.rules['captures'] = {'t3476_40':dict(cp=0.1),'crew':dict(cp=0.2)}
        src.draft.army = src.army.combine(trophy())
        src.units.update(fixture.rules['captures'])
        src.army.parts.append('{Tags "+garrisoned" "player_veh" 0xf045}')
        before=src.army.text()
        src.economy['caps'][0] = 10.0999
        with self.assertRaisesRegex(ValueError,'Stage CP'):
            src.move(4,1)
        self.assertEqual(src.army.text(),before)
        self.assertFalse(src.history)
        src.economy['caps'][0] = 10.1
        src.move(4,1)
        self.assertEqual([r[1] for r in src.army.rows[-2:]],[1,0])
        self.assertEqual(src.used(1),Decimal('10.1'))
        self.assertNotIn('+garrisoned',src.army.text())
        self.assertIn('boots',src.army.text())
        src.undo()
        self.assertEqual(src.army.text(),before)
        src.economy['caps'][0] = 10.2
        src.move(5,1)
        self.assertEqual([r[1] for r in src.army.rows[-2:]],[0,1])
        self.assertEqual(src.used(1),Decimal('10.2'))
        # The transfer only charges for the vehicle.
        for total in (12.0999,12.1):
            dst.economy['total'] = total
            send(a,a.planner,4,fixture.out)
            event(b,a.net.out.get_nowait(),fixture.out)
            event(a,b.net.out.get_nowait(),fixture.out)
            if total < 12.1:
                self.assertIn('Not enough army CP',a.planner.notice)
                self.assertEqual(len(dst.army.rows),4)
        self.assertEqual(dst.used(),Decimal('12.1'))
        self.assertEqual(src.used(1),Decimal('10.2'))
        dst.economy['caps'][0] = 10.0999
        with self.assertRaisesRegex(ValueError,'Stage CP'):
            dst.move(4,1)
        self.assertEqual(dst.army.rows[-1][1],0)
        dst.economy['caps'][0] = 10.1
        dst.move(4,1)
        dst.validate()
        self.assertEqual(dst.used(1),Decimal('10.1'))
