from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import json
from zipfile import ZipFile
from unittest.mock import patch

from army_builder import Builder
from catalog import Resources,catalog,digest
from client import planning_save, sync_slot
from conquest import Save, Army, join, split
from manager import game_root
from planner import Planner
from session import unpack,roster
import test_conquest


class BuilderTests(unittest.TestCase):
    def test_selected_research_is_already_in_total(self):
        view=SimpleNamespace(model=SimpleNamespace(tech={'gun':{'rp':2},'other':{'rp':2}}),
                             pending=['gun'],remaining=Decimal(1))
        for left in (1,0,-1):
            view.remaining=Decimal(left)
            self.assertEqual(Planner.research_over_budget(view,'gun'),left<0)
            self.assertTrue(Planner.research_over_budget(view,'other'))

    def test_enemy_capture_is_owned_only_and_costs_real_cp(self):
        from ui_sandbox import example_capture
        from capacity import validate_pair
        rules=self.rules
        self.assertIn('rus',rules['factions'])
        draft=self.b.draft
        draft.army=example_capture(draft,rules)
        captured=Builder(draft,rules)
        key=draft.army.rows[-1][0]
        self.assertIn(key,rules['captures'])
        self.assertTrue(captured.units[key]['owned_only'])
        self.assertEqual(captured.used(),0)
        self.assertEqual(captured.used(0),rules['captures'][key]['cp'])
        with self.assertRaisesRegex(ValueError,'unavailable'):
            captured.recruit(key,0)
        captured.move(0,1)
        validate_pair(captured.draft,captured.draft,rules)
        self.assertEqual(captured.used(1),rules['captures'][key]['cp'])

    def test_full_deployment_can_recruit_to_reserve_and_swap_units(self):
        b=self.b
        b.economy=dict(b.economy,total=11)
        b.recruit(self.rifle,1)
        b.recruit(self.officer,0)
        self.assertEqual((b.used(),b.used(0),b.info['mp']),(11,2,'1066'))
        b.validate()
        with self.assertRaisesRegex(ValueError,'Army CP'):
            b.move(1,1)
        b.move(0,0)
        b.move(1,1)
        self.assertEqual((b.used(),b.used(0)),(2,11))
        b.validate()

    @classmethod
    def setUpClass(cls):
        cls.root=game_root()
        resources=Resources(cls.root,'')
        try:
            cls.rules=catalog(resources,dict(army='ger',enemyArmy='rus',resources='3'))
        finally:
            resources.close()

    def setUp(self):
        f=test_conquest.TestCommand()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.folder=f.root
        self.host=f.host
        self.host.info.update(army='ger',enemyArmy='rus',resources='3',name='"Host"')
        local=sync_slot(self.host,self.folder/'guest',self.folder/'backup',rules=self.rules)
        self.b=Builder(local,self.rules)
        self.rifle='squad_sicherung_con(ger)'
        self.officer='single_officer(ger)'

    def test_recruitment_balance_tracks_spending_undo_and_fractional_prices(self):
        b=self.b
        b.info['mp']='81'
        gun='75mm_leig18'
        b.research(gun)
        self.assertEqual(b.recruitment_cost(gun),('360','mp',Decimal('-279')))
        with self.assertRaisesRegex(ValueError,r'Not enough MP\. You need 279 more'):
            b.recruit(gun,0)
        self.assertEqual(b.info['mp'],'81')
        self.assertFalse(b.army.rows)
        b.units[self.officer]=dict(b.units[self.officer],mp='81.0001')
        self.assertEqual(b.recruitment_cost(self.officer)[2],Decimal('-0.0001'))
        b.info['mp']='81.0001'
        self.assertEqual(b.recruitment_cost(self.officer)[2],0)
        b.recruit(self.officer,0)
        self.assertLess(b.recruitment_cost(self.rifle)[2],0)
        b.undo()
        self.assertGreater(b.recruitment_cost(self.rifle)[2],0)

    def test_drag_buy_targets_and_rejections(self):
        editor=Planner.__new__(Planner)
        from army_view import ArmyView
        files=Resources(self.root,'',menu='load')
        self.addCleanup(files.close)
        editor.view=ArmyView(files)
        editor.model=self.b
        editor.stage=1
        editor.offset={}
        editor.clear_drag=editor.refresh=editor.inspect_card=lambda:None
        editor.drag_origin=(100,500)
        editor.drag_photo=None
        editor.left=editor.top=0
        editor.a=SimpleNamespace(u=lambda n:n)
        editor.scale=1
        def drop(x,y=500):
            editor.selected=('store',self.officer)
            editor.drag=(0,0,0,0,'card',None,'',editor.selected)
            editor.drop(SimpleNamespace(x=x,y=y))
        drop(102)
        drop(3200,1800)
        self.assertFalse(self.b.army.rows)
        editor.drag_photo=object()
        for x,y in ((650,500),(50,267),(1503,1214),(1499,300)):
            drop(x,y)
            self.assertFalse(self.b.army.rows)
            self.assertEqual(self.b.info['mp'],'1200')
        editor.drag_photo=None
        drop(2000)
        drop(3200)
        self.assertEqual([s for _,s,_ in self.b.army.rows],[0,1])
        self.assertEqual(self.b.info['mp'],'1080')
        self.b.undo()
        self.assertEqual(self.b.info['mp'],'1140')
        editor.stage=2
        drop(3200)
        self.assertIn('Research',editor.notice)
        self.b.research('reinforcement_stage_2')
        self.b.economy=dict(self.b.economy,caps=[60,1,100,120,140])
        drop(3200)
        self.assertIn('Stage CP',editor.notice)
        self.assertEqual(self.b.info['mp'],'1140')
        self.assertEqual(len(self.b.army.rows),1)

    def test_reference_economy_and_round(self):
        b=self.b
        self.assertEqual(b.economy['caps'],[60,80,100,120,140])
        self.assertEqual(b.economy['start'],dict(mp='1200',rp='10',ap='1200',sp='5'))
        b.recruit(self.officer,0)
        with self.assertRaisesRegex(ValueError,'Research'):
            b.move(0,2)
        b.research('reinforcement_stage_2')
        b.move(0,2)
        b.recruit(self.rifle,1)
        self.assertEqual(b.info['mp'],'1066')
        self.assertEqual((b.used(),b.used(1),b.used(2)),(13,11,2))
        self.assertEqual(b.refund(1),Decimal('59.2'))
        b.dismiss(1)
        self.assertEqual(b.info['mp'],'1125.2')
        b.undo()
        b.research(['squad_officer_con(ger)','reinforcement_stage_3'])
        self.assertEqual(b.info['rp'],'7')
        saved=b.save(self.folder/'backup')
        self.assertEqual(saved.army.text(),b.army.text())
        self.assertTrue((self.folder/'backup'/(b.local.digest+'.sav')).exists())
        joint=join(self.host,unpack(roster(saved,None)),self.folder)
        result=Save(joint)
        result.info['playedGames']='1'
        paths=split(result,joint.with_name('commanders.json'),self.folder,[])
        guest=Save(paths[1])
        self.assertEqual({(k,s) for k,s,_ in guest.army.rows},{(self.officer,2),(self.rifle,1)})
        self.assertEqual(saved.info['unlockedResearch'],guest.info['unlockedResearch'])
        for k in ('ap','mp','rp','sp'):
            self.assertEqual(Decimal(saved.info[k]),Decimal(guest.info[k]))

    def test_limits_and_conflicts(self):
        b=self.b
        for _ in range(5):
            b.recruit(self.rifle,1)
        with self.assertRaisesRegex(ValueError,'limit'):
            b.recruit(self.rifle,1)
        with self.assertRaisesRegex(ValueError,'Research'):
            b.move(0,4)
        b.info['rp']='0'
        with self.assertRaisesRegex(ValueError,'RP'):
            b.research('reinforcement_stage_3')
        self.assertEqual(len(b.army.rows),5)
        b.local.path.write_bytes(b'concurrent edit')
        with self.assertRaisesRegex(ValueError,'changed'):
            b.save(self.folder/'backup')
        self.assertEqual(b.local.path.read_bytes(),b'concurrent edit')

    def test_support_is_isolated_from_online_armies(self):
        key='80mm_sgrw34_mortar_barrage'
        with self.assertRaisesRegex(ValueError,'preview-only'):
            self.b.recruit(key,0)
        b=Builder(self.b.local,self.rules,testing=True)
        b.research(key)
        b.recruit(key,0)
        self.assertEqual((b.info['sp'],b.info['mp']),('3','1200'))
        with self.assertRaisesRegex(ValueError,'star'):
            b.move(0,1)
        b.move(0,6)
        self.assertEqual(b.used(6),8)
        b.dismiss(0)
        self.assertEqual(b.info['sp'],'5')

    def test_unknown_capture_can_be_kept_or_released_without_credit(self):
        b=self.b
        b.army.rows.append(('t3476_42',0,' 0x8888'))
        b.army.parts.extend(['{Entity "t3476_42" 0x8888 {MID 33}}',
                             '{Inventory 0x8888 {box {item "trophy"}}}'])
        b.recruit(self.officer,1)
        self.assertEqual(b.used(),2)
        before=b.army.text()
        balances=b.info.copy()
        saved=b.save(self.folder/'backup')
        self.assertEqual(saved.army.text(),before)
        with self.assertRaisesRegex(ValueError,'Unsupported'):
            b.move(0,1)
        with self.assertRaisesRegex(ValueError,'sale price'):
            b.dismiss(0)
        with self.assertRaisesRegex(ValueError,'unpriced'):
            b.release(1)
        editor=SimpleNamespace(model=b,selected=('army',0),title_for=str,clear_selection=lambda:None)
        with patch('planner.messagebox.askyesno',side_effect=(False,True)):
            Planner.release(editor)
            self.assertEqual(b.army.text(),before)
            Planner.release(editor)
        self.assertNotIn('0x8888',b.army.text())
        self.assertEqual(b.info,balances)
        self.assertEqual(b.army.rows,[saved.army.rows[1]])
        b.undo()
        self.assertEqual(b.army.text(),before)

    def test_unknown_unit_does_not_bypass_limits_or_deploy(self):
        b=self.b
        b.recruit(self.rifle,1)
        b.army.rows.append(('capture',1,' 0x8888'))
        b.army.parts.append('{Entity "tank" 0x8888 {MID 99}}')
        b.validate(ready=False)
        with self.assertRaisesRegex(ValueError,'Move it to reserve'):
            b.validate()
        b.move(1,0)
        b.validate()
        b.economy=dict(b.economy,total=10)
        with self.assertRaisesRegex(ValueError,'Army CP'):
            b.validate()
        b.economy=dict(b.economy,total=550,caps=[10,80,100,120,140])
        with self.assertRaisesRegex(ValueError,'Stage 1'):
            b.validate(ready=False)

    def test_damaged_over_limit_army_can_recover_without_replacement_money(self):
        b=self.b
        b.recruit(self.rifle,1)
        b.recruit(self.officer,1)
        key,stage,ids=b.army.rows[0]
        b.army.rows[0]=key,stage,ids.replace('0x8000','0xffffffff')
        b.army.parts.pop(0)
        b.info['mp']='0'
        b.economy=dict(b.economy,total=10)
        before=b.army.text()
        with self.assertRaisesRegex(ValueError,'Army CP'):
            b.validate()
        with self.assertRaisesRegex(ValueError,'MP'):
            b.reinforce(0,True)
        credit=b.refund(0)
        self.assertGreater(credit,0)
        self.assertFalse(b.releasable(0))
        b.dismiss(0)
        self.assertEqual(Decimal(b.info['mp']),credit)
        b.validate()
        b.undo()
        self.assertEqual(b.army.text(),before)
        # Without a casualty price, retain the explicit no-refund escape hatch.
        unit=b.units[self.rifle]
        b.units[self.rifle]=dict(unit,crew_cost=[None,*unit['crew_cost'][1:]])
        with self.assertRaisesRegex(ValueError,'sale price'):
            b.dismiss(0)
        editor=SimpleNamespace(model=b,selected=('army',0),title_for=str,clear_selection=lambda:None)
        with patch('planner.messagebox.askyesno',side_effect=(False,True)) as confirm:
            Planner.release(editor)
            self.assertEqual(b.army.text(),before)
            Planner.release(editor)
            self.assertIn('no refund',confirm.call_args.args[1])
        self.assertEqual(b.info['mp'],'0')
        self.assertEqual(b.used(),2)
        self.assertFalse(b.releasable(0))
        b.validate()
        b.undo()
        self.assertEqual(b.army.text(),before)

    def test_release_vehicle_or_dismiss_crew_keeps_other_rows(self):
        from test_debrief import trophy
        b=self.b
        b.recruit(self.officer,1)
        b.draft.army=b.army.combine(trophy())
        b.units['crew']=dict(mp='10',cp=2)
        before=b.army.text()
        old=b.info.copy()
        editor=SimpleNamespace(model=b,selected=('army',1),title_for=str,clear_selection=lambda:None)
        with patch('planner.messagebox.askyesno',return_value=True) as confirm:
            Planner.release(editor)
            self.assertIn('Linked units',confirm.call_args.args[1])
        self.assertNotIn('0xf045',b.army.text())
        self.assertIn('boots',b.army.text())
        self.assertEqual(b.info,old)
        b.undo()
        self.assertEqual(b.army.text(),before)
        editor.selected=('army',2)
        with patch('planner.messagebox.askyesno',side_effect=(False,True)) as confirm:
            Planner.dismiss(editor)
            self.assertEqual(b.army.text(),before)
            Planner.dismiss(editor)
            self.assertIn('detached',confirm.call_args.args[1])
        self.assertEqual(Decimal(b.info['mp']),Decimal(old['mp'])+8)
        saved=b.save(self.folder/'backup')
        self.assertNotIn('0xf046',saved.army.text())
        self.assertIn('t3476_40',saved.army.text())
        self.assertEqual(saved.army.rows[0][0],self.officer)

    def test_empty_stage_cannot_be_readied_until_reinforced(self):
        from capacity import validate_pair
        b=self.b
        b.recruit(self.officer,1)
        b.army.rows[0]=self.officer,1,' 0xffffffff'
        b.army.parts.clear()
        with self.assertRaisesRegex(ValueError,'survivors'):
            b.validate()
        with self.assertRaisesRegex(ValueError,'survivors'):
            validate_pair(b.draft,b.draft,self.rules)
        b.move(0,0)
        with self.assertRaisesRegex(ValueError,'surviving'):
            b.move(0,1)
        b.reinforce(0,True)
        b.move(0,1)
        b.validate()

    def test_british_carrier_price_and_seating(self):
        b=Builder(planning_save(self.host,faction='eng',rules=self.rules),self.rules)
        key='squad_carrier_early_con(eng)'
        b.research(['squad_rifle_early_con(eng)',key])
        b.recruit(key,1)
        # Three chassis (80 + 65 + 65) and three crews (5 + 9 + 9 each).
        self.assertEqual((b.info['rp'],b.info['mp'],b.used(1)),('7','921',21))
        self.assertEqual(b.units[key]['vehicles'],[(0,'bren_carrier_boys'),(4,'bren_carrier'),(8,'bren_carrier')])
        self.assertEqual(len(b.army.parts),12)
        for i in (0,4,8):
            self.assertTrue(b.army.parts[i].startswith('{Entity "bren_carrier'))
            self.assertIn('mp/eng/early/driver',b.army.parts[i+1])
            self.assertIn('mp/eng/early/rifle',b.army.parts[i+2])
            self.assertIn('sec_com_sgt' if i==0 else 'detach_com_cpl',b.army.parts[i+3])
        self.assertEqual(Army(b.army.text()).rows,b.army.rows)
        self.assertIn('squad_carrier_late_con(can)',b.units)
        self.assertIn('squad_recce_carrier_mid_con(eng)',b.units)
        mech=b.units['squad_rifle_mech_late_con(can)']
        self.assertEqual((mech['mp'],mech['cp']),('330',19))

    def test_unavailable_research_preserves_progress_and_prerequisites(self):
        rules=self.rules
        ger=rules['factions']['ger']
        tech=dict(ger['tech'],missing=dict(requires=[],rp='2'),dead_end=dict(requires=['missing'],rp='1'),
                  bridge=dict(requires=[],rp='1'),custom_upgrade=dict(requires=['bridge'],rp='2',upgrade=True))
        custom=dict(rules,factions={'ger':dict(ger,tech=tech)})
        b=Builder(self.b.local,custom)
        editor=SimpleNamespace(model=b,known=b.known(),pending=[],title_for=str)
        with self.assertRaisesRegex(ValueError,'Unavailable'):
            Planner.toggle(editor,'dead_end')
        self.assertFalse(editor.pending)
        for key in ('dead_end','missing','80mm_sgrw34_mortar_barrage'):
            with self.assertRaisesRegex(ValueError,'Unavailable'):
                b.research(['reinforcement_stage_2',key])
        self.assertEqual((b.info['rp'],b.version),('10',0))
        self.assertNotIn('unlockedResearch',b.info)
        b.research(['custom_upgrade','defense_level_1'])
        self.assertTrue({'bridge','custom_upgrade','reinforcement_stage_2','defense_level_1'}<=b.known())
        self.assertEqual(b.info['rp'],'6')
        b.info['unlockedResearch']+=' {"dead_end"}'
        self.assertIn('dead_end',b.known())

    def test_partial_ammo_preserves_gear(self):
        b=self.b
        b.recruit(self.rifle,1)
        b.army.parts.append('{Inventory 0x8000 {box {item "rifle_ger" "clip" "ammo" 2 {cell 1 1}} {item "trophy"}}}')
        price=b.supplies([0])
        self.assertEqual(price,Decimal('0.06'))
        b.supplies([0],True)
        self.assertIn('"ammo" 5',b.army.parts[-1])
        self.assertIn('"trophy"',b.army.parts[-1])
        self.assertEqual(b.info['ap'],'1199.94')
        b.undo()
        self.assertIn('"ammo" 2',b.army.parts[-1])

    def test_reinforce_keeps_survivors(self):
        b=self.b
        b.recruit(self.rifle,1)
        b.army.parts.pop(0)
        name,stage,ids=b.army.rows[0]
        b.army.rows[0]=name,stage,ids.replace('0x8000','0xffffffff')
        originals=b.army.parts.copy()
        self.assertEqual(b.reinforce(0,True),10)
        self.assertEqual(b.info['mp'],'1116')
        self.assertEqual(b.army.parts[1:],originals)
        self.assertNotIn('0xffffffff',b.army.rows[0][2])
        b.undo()
        self.assertIn('0xffffffff',b.army.rows[0][2])

    def test_loose_and_packed_overrides(self):
        with TemporaryDirectory(dir=self.folder) as tmp:
            folder=Path(tmp)
            key='set/dynamic_campaign/unit_research_ger.set'
            with ZipFile(self.root/'resource/gamelogic.pak') as z:
                data=z.read(key)
            import re
            changed,n=re.subn(rb'("squad_officer_con\(ger\)"\s*requires\s*"[^"]*"\s*costs\s+)\d+',rb'\g<1>9',data)
            self.assertTrue(n)
            with ZipFile(folder/'override.pak','w') as z:
                z.writestr(key,changed)
            icon=self.rules['factions']['ger']['units'][self.officer]['icon'][0]
            target=folder/'interface'/icon
            target.parent.mkdir(parents=True)
            target.write_bytes(b'changed icon')
            with patch('catalog.mod_dirs',return_value=[folder]):
                v=Resources(self.root,'')
                self.addCleanup(v.close)
                rules=catalog(v,self.host.info)
                v.close()
            self.assertNotEqual(digest(rules),digest(self.rules))
            self.assertEqual(digest(rules),digest(json.loads(json.dumps(rules))))
            b=Builder(self.b.local,rules)
            self.assertEqual(b.path('reinforcement_stage_3')[1],10)
            self.assertNotEqual(b.units[self.officer]['icon'],self.b.units[self.officer]['icon'])
            b.research('reinforcement_stage_3')
            self.assertEqual(b.info['rp'],'0')
