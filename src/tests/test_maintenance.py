"""Conquest maintenance fixtures based on serialized campaign.scn overrides."""
from decimal import Decimal
from types import SimpleNamespace
import unittest

from army_builder import Builder
from conquest import Army
from maintenance import maintenance_catalog, vehicle_rates

RULES="""{Standard {ResupplyCost {Human {Weight 1 AP}}
{Vehicles {Weight 2 AP} {BrokenComponent {body 40 % MP 1 % AP}
{track 10 % MP 1 % AP} {other 2 % MP 1 % AP}}}}}"""
TRACK='{Component "trackleft" {State broken} {Health 0}}'
BODY='{Component "body" {State broken} {Health 0} {HealthBroken 2423.24}}'
KEEP=('{Component "shield" {State destroyed} {Health 0}}'
      '{Component "engine" {HealthBroken 123}}{Armor {wounds {damage "trackleft" 1 1}}}'
      '{Weaponry {State {Bullets 0}}}{FuelBag {Remain 0.5}}')
SHELL='{item "bulletger_37" "aphe" "ammo" 21 {cell 1 2}}'
BOX='{Inventory 0x8000 {box {clear}'+SHELL+'{item "trophy" 1 {cell 2 2}}}}'


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        a=Army()
        a.rows=[('unit',1,' 0x8000 0x8001 0xffffffff')]
        a.parts=['{Entity "gun" 0x8000 '+TRACK+BODY+KEEP+'}',
                 '{Human "mp/ger/crew" 0x8001 {MID 4}}',BOX,
                 '{Inventory 0x8001 {box {item "rifle" "ammo" 2 {cell 0 0}}}}']
        local=SimpleNamespace(army=a,info=dict(army='ger',mp='120',ap='5'))
        unit=dict(crew=['mp/ger/crew','mp/ger/crew'],crew_cost=['5','6.25'],vehicles=[[0,'gun']])
        economy=dict(vehicle_rates(RULES),ammo_rate='1',chassis_mp={'gun':'180'},
                     vehicle_ammo={'gun':{'bulletger_37 aphe ammo':[23,'100']}})
        faction=dict(units={'unit':unit},tech={},skipped=[])
        self.b=Builder(local,dict(factions={'ger':faction},economy=economy,ammo={'rifle ammo':[5,'20']}))

    def test_repairs_are_atomic_and_reversible(self):
        b=self.b
        before=b.army.text()
        self.assertEqual(b.repair([0]),(90,Decimal('3.6')))
        self.assertEqual(b.army.text(),before)
        b.info['ap']='3'
        with self.assertRaisesRegex(ValueError,'AP'):
            b.repair([0],True)
        self.assertEqual((b.version,b.info['mp'],b.army.text()),(0,'120',before))
        b.info['ap']='5'
        b.repair([0],True)
        self.assertEqual((b.info['mp'],b.info['ap']),('30','1.4'))
        self.assertEqual(b.army.text(),before.replace(TRACK,'').replace(BODY,''))
        Army(b.army.text())
        with self.assertRaisesRegex(ValueError,'No supported'):
            b.repair([0],True)
        b.undo()
        self.assertEqual(b.army.text(),before)

    def test_captured_gun_with_interrupted_shield_repair(self):
        b=self.b
        broken='{Component "shield"\r\n\t{State broken}\r\n\t{RepairTimeLeft 8.63}\r\n\t{Health 0}\r\n}'
        b.army.parts[0]='{Entity "gun" 0x8000 {CapturedByUser}'+broken+'{Component "body" {Health 40.0157}}}'
        before=b.army.text()
        self.assertEqual(b.repair([0],True),(Decimal('3.6'),Decimal('1.8')))
        self.assertEqual(b.army.text(),before.replace(broken,''))
        self.assertEqual((b.info['mp'],b.info['ap']),('116.4','3.2'))
        b.undo()
        self.assertEqual(b.army.text(),before)

    def test_invalid_repair_timer_does_not_charge_or_change_vehicle(self):
        b=self.b
        original=b.army.parts[0]
        for timer in ('-1','NaN','8.63} {RepairTimeLeft 2'):
            with self.subTest(timer=timer):
                b.army.parts[0]=original.replace('{Health 0}', '{RepairTimeLeft '+timer+'} {Health 0}',1)
                before=b.army.text()
                with self.assertRaisesRegex(ValueError,'record'):
                    b.repair([0],True)
                self.assertEqual((b.version,b.info['mp'],b.info['ap'],b.army.text()),(0,'120','5',before))

    def test_mixed_partial_stacks_and_no_duplicate_billing(self):
        b=self.b
        before=b.army.text()
        self.assertEqual(b.supplies([0,0]),Decimal('0.46'))
        self.assertEqual(b.version,0)
        b.supplies([0],True)
        self.assertEqual(b.info['ap'],'4.54')
        self.assertEqual(b.army.parts[2],BOX.replace('21','23'))
        self.assertIn(KEEP,b.army.parts[0])
        b.undo()
        self.assertEqual(b.army.text(),before)

    def test_unsupported_fields_and_ambiguous_stacks(self):
        b=self.b
        b.economy['repairs']['body']=None
        with self.assertRaisesRegex(ValueError,'price'):
            b.repair([0],True)
        b.army.parts[0]=b.army.parts[0].replace('Health 0','Health 0}{newField 7')
        with self.assertRaisesRegex(ValueError,'record'):
            b.repair([0],True)
        b.army.parts[2]=BOX.replace(SHELL,SHELL+SHELL[:-1]+'{user "custom"}}')
        with self.assertRaisesRegex(ValueError,'split'):
            b.supplies([0],True)
        self.assertEqual(b.version,0)

    def test_resupply_preserves_unknown_fields_and_rejects_unpriced_ammo(self):
        b=self.b
        b.army.parts[2]=BOX.replace(SHELL,SHELL[:-1]+'{user "custom"}}')
        old=b.army.parts[2]
        self.assertEqual(b.supplies([0],True),Decimal('0.06'))
        self.assertEqual(b.army.parts[2],old)
        b.undo()
        b.army.parts[2]=BOX
        b.economy['vehicle_ammo_rate']=None
        with self.assertRaisesRegex(ValueError,'ammo cost'):
            b.supplies([0],True)
        self.assertEqual((b.info['ap'],b.army.parts[2]),('5',BOX))

    def test_replacement_requires_a_positive_member_price(self):
        b=self.b
        for invalid in ('0','-1',None,'NaN'):
            b.units['unit']['crew_cost'][1]=invalid
            with self.assertRaisesRegex(ValueError,'MP price'):
                b.reinforce(0,True)
        self.assertEqual(b.version,0)
        b.units['unit']['crew_cost'][1]='6.25'
        self.assertEqual(b.reinforce(0,True),Decimal('6.25'))
        self.assertEqual(b.info['mp'],'113.75')
        self.assertIn(KEEP,b.army.text())

    def test_captured_crew_and_reordered_survivors_are_ambiguous(self):
        b=self.b
        old=b.army.parts[0]
        b.army.parts[0]=old[:-1]+'{CapturedByUser}}'
        with self.assertRaisesRegex(ValueError,'captured'):
            b.reinforce(0,True)
        b.army.parts[0]=old
        b.army.parts[1]=b.army.parts[1].replace('mp/ger/crew','mp/fin/crew')
        with self.assertRaisesRegex(ValueError,'composition'):
            b.reinforce(0,True)
        self.assertEqual(b.version,0)

    def test_mounted_definition_inherits_shell_weight(self):
        files={'set/stuff/shell/bulletger_37.aphe.ammo':'{from "pattern aphe" {mass 1.31}}',
               'set/stuff/shell/aphe.pattern':'{from "pattern generic"}',
               'set/stuff/shell/generic.pattern':'{bullet {inventory {weight 100}}}',
               'entity/-vehicle/a/gun.def':'{extender "inventory" {box {item "bulletger_37 aphe" 23}}}'}
        vfs=SimpleNamespace(files={k:(1,) for k in files},read=lambda k:files[k].encode())
        rules={}
        maintenance_catalog(vfs,SimpleNamespace(chassis={'gun':(Decimal(180),6)}),rules,RULES,{'gun'})
        self.assertEqual(rules['vehicle_ammo']['gun'],{'bulletger_37 aphe ammo':[23,'100']})
        self.assertEqual(rules['chassis_mp'],{'gun':'180'})
        self.assertIsNone(vehicle_rates(RULES.replace('2 AP','2 MP'))['vehicle_ammo_rate'])
