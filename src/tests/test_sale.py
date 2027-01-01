from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase

from army_builder import Builder
from catalog import economy
from conquest import Army, DEAD


RULES="""{Standard
    {GlobalMaxCP 100}{StageCP 50 70}
    {SellFactor 0.7 0 0 0}
    {Resources {MP {StartVal 100}}{AP {StartVal 50}}{RP {StartVal 3}}{SP {StartVal 1}}}
    %s}"""


class VeteranSaleTests(TestCase):
    def setUp(self):
        a=Army()
        a.rows=[('gun',0,' 0x8020 '+DEAD+' '+DEAD),('squad',0,' 0x8030')]
        a.parts=['{Entity "gun" 0x8020 {MID 4} {CapturedByUser}}',
                 '{Inventory 0x8020 {box {item "shell" 8}}}',
                 '{Human "mp/red/crew" 0x8030 {MID 5} {XP 30}}',
                 '{Inventory 0x8030 {box {item "boots"}}}',
                 '{Link 0x8030 {0x8020 "gunner"}}']
        local=SimpleNamespace(army=a,info=dict(army='red',mp='100.5',ap='50'))
        units={'gun':dict(mp='250',crew_cost=['5','5'],vehicles=[[0,'gun']]),
               'squad':dict(mp='10',crew_cost=['10'],vehicles=[])}
        faction=dict(units=units,tech={},skipped=[])
        rules=economy(RULES%'{ScavengedVehicleSellFactor (/ 3 5) 0 0 0}')
        self.b=Builder(local,dict(factions={'red':faction},economy=rules,ammo={}))

    def test_captured_vehicle_only_and_linked_survivor(self):
        b=self.b
        before=b.army.text()
        self.assertEqual(b.refund(0),144)
        self.assertEqual(b.refund(1),7)
        self.assertEqual((b.version,b.army.text()),(0,before))
        b.dismiss(0)
        self.assertEqual(b.info,dict(army='red',mp='244.5',ap='50'))
        self.assertEqual(b.army.rows,b.local.army.rows[1:])
        self.assertEqual(b.army.parts,b.local.army.parts[2:4])
        Army(b.army.text())
        b.undo()
        self.assertEqual((b.info['mp'],b.army.text()),('100.5',before))

    def test_normal_rate_or_absent_scavenged_factor(self):
        b=self.b
        b.economy=economy(RULES%'')
        self.assertEqual(b.refund(0),168)
        b.economy['scavenged_sell']='0.05'
        b.army.parts[0]=b.army.parts[0].replace('{CapturedByUser}','')
        self.assertEqual(b.refund(0),168)

    def test_no_credit_for_missing_chassis_or_empty_squad(self):
        b=self.b
        b.army.rows=[('gun',0,' '+DEAD+' 0x8030 '+DEAD)]
        b.army.parts=b.army.parts[2:4]
        self.assertTrue(b.releasable(0))
        b.economy['chassis_mp']={'gun':'240'}
        self.assertEqual(b.refund(0),Decimal('3.5'))
        b.army.rows=[('gun',0,(' '+DEAD)*3)]
        b.army.parts=[]
        self.assertEqual(b.refund(0),0)
        self.assertTrue(b.releasable(0))
