from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase

from army_builder import Builder
from conquest import Army, DEAD
from replacement_crew import crew_for_row


def gun(name,breed,price):
    return dict(vehicles=[[0,name]],vehicle=name,crew=[breed]*4,crew_cost=[price]*4)


class CapturedCrewTests(TestCase):
    def setUp(self):
        army=Army()
        army.rows=[('field_gun',0,' 0xa000'+(' '+DEAD)*4)]
        army.parts=['{Entity "field_gun" 0xa000 {CapturedByUser} {MID 6} {Score 12}}',
                    '{Inventory 0xa000 {box {item "trophy" 1 {cell 1 2}}}}']
        save=SimpleNamespace(army=army,info=dict(army='red',mp='45.5',ap='100'))
        self.local='mp/red/mid/gunner'
        source=gun('field_gun','mp/blue/mid/gunner','3')
        units={'howitzer':gun('howitzer',self.local,'6.25')}
        factions={'red':dict(units=units,tech={},skipped=[]),'blue':dict(units={'field_gun':source})}
        self.b=Builder(save,dict(factions=factions,economy={},ammo={}))

    def test_replace_from_local_priced_crew_and_undo(self):
        b=self.b
        b.units['other']=gun('other','mp/red/early/gunner','4')
        before=b.army.text()
        self.assertEqual(crew_for_row(b,0),[self.local]*4)
        self.assertEqual(b.reinforce(0),25)
        self.assertEqual(b.army.text(),before)
        self.assertEqual(b.version,0)
        self.assertEqual(b.reinforce(0,True),25)
        self.assertEqual((b.info['mp'],b.info['ap']),('20.5','100'))
        self.assertEqual(b.army.text().count('{Human "'+self.local+'"'),4)
        self.assertNotIn('mp/blue/',b.army.text())
        self.assertEqual(b.army.parts[4:],b.local.army.parts)
        self.assertNotIn(DEAD,b.army.rows[0][2])
        Army(b.army.text())
        b.undo()
        self.assertEqual(b.army.text(),before)

    def test_live_foreign_crew_inventory_and_links_are_preserved(self):
        b=self.b
        name,wave,raw=b.army.rows[0]
        b.army.rows[0]=(name,wave,raw.replace(DEAD,'0xa010',1))
        b.army.parts+=['{Human "mp/green/late/rifle" 0xa010 {MID 13} {Experience 7}}',
                       '{Inventory 0xa010 {box {item "rifle" 1 {cell 0 0}}}}',
                       '{Link 0xa010 {0xa000 "gunner"}}']
        original=b.army.parts.copy()
        labels=['mp/green/late/rifle']+[self.local]*3
        self.assertEqual(crew_for_row(b,0),labels)
        self.assertEqual(b.reinforce(0,True),Decimal('18.75'))
        self.assertEqual(crew_for_row(b,0),labels)
        self.assertEqual(b.army.parts[3:],original)
        Army(b.army.text())

    def test_unavailable_or_ambiguous_crew_never_uses_source_faction(self):
        b=self.b
        before=b.army.text()
        del b.units['howitzer']
        with self.assertRaisesRegex(ValueError,'captured'):
            b.reinforce(0,True)
        b.units['a']=gun('a','mp/red/late/gunner','5')
        self.assertEqual(b.reinforce(0),20)
        b.units['b']=gun('b','mp/red/early/gunner','6')
        with self.assertRaisesRegex(ValueError,'captured'):
            b.reinforce(0,True)
        self.assertEqual((b.version,b.info['mp'],b.army.text()),(0,'45.5',before))

    def test_unaffordable_crew_and_wrong_chassis_are_atomic(self):
        b=self.b
        b.info['mp']='1'
        before=b.army.text()
        with self.assertRaisesRegex(ValueError,'MP'):
            b.reinforce(0,True)
        self.assertEqual((b.version,b.info['mp'],b.army.text()),(0,'1',before))
        b.army.parts[0]=b.army.parts[0].replace('field_gun','other_gun')
        with self.assertRaisesRegex(ValueError,'captured vehicle'):
            b.reinforce(0,True)
        self.assertEqual(b.version,0)
