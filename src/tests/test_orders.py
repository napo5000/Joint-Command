import json
from unittest import TestCase
from zipfile import ZipFile

import test_conquest
from conquest import Save, blocks, join, split, refs
from joint_orders import build, identify, triggers, SCRIPT, intact, ensure_installed


class OrdersTests(TestCase):
    def setUp(self):
        self.pair=test_conquest.TestCommand()
        self.pair.setUp()
        self.addCleanup(self.pair.doCleanups)
        self.root=self.pair.root

    def test_identical_rosters_remap_and_return(self):
        guest=self.pair.host
        host=Save(guest.write(self.root,'copy',guest.info,guest.army))
        host.army.parts.append('{Tags "jc_p2_4" 0x8000}')
        path=join(host,guest,self.root,orders='JointCommand|test')
        battle=Save(path)
        state=path.with_name('commanders.json')
        roster=json.loads(state.read_text())['roster']
        expected={unit:wave for _,wave,ids,owner in roster if owner for unit in refs(ids)}
        tagged={unit:stage for stage in range(1,6) for part in battle.army.parts
                if '"jc_p2_%d"'%stage in part for unit in refs(part)}
        self.assertEqual(expected,tagged)
        self.assertEqual(len(tagged),3)
        self.assertTrue(intact(battle.army,roster))
        self.assertFalse(intact(guest.army,roster))
        battle.info['playedGames']='1'
        for p in split(battle,state,self.root,[]):
            saved=Save(p)
            self.assertNotIn('jc_p2_',saved.army.text())
            self.assertNotIn('mods',saved.info)
            self.assertIn('"_user" "player"',saved.army.text())

    def test_package(self):
        root=self.root/'steamapps/common/goh'
        (root/'resource/map').mkdir(parents=True)
        base=b'{"player" {operation set} {var "enemyid$"} {var "dcg_on$"}}'
        with ZipFile(root/'resource/map/multi.pak','w') as pak:
            pak.writestr('multi/dcg_script.inc',base)
        mod=root/'mods/custom/resource'/SCRIPT
        mod.parent.mkdir(parents=True)
        mod.write_bytes(base+b'\n{"custom"}')
        mods='"custom:0"'
        package=build(root,mods,root/'mods')
        self.assertTrue((package/'resource'/SCRIPT).read_bytes().startswith(mod.read_bytes()))
        self.assertFalse(identify(root,None)[0])
        self.assertTrue(identify(root,mods)[0])
        with self.assertRaises(ValueError):
            build(root,None,root/'mods')
        entries=list(blocks('{triggers '+triggers().decode()+'}','triggers'))
        self.assertEqual(len(entries),5)
        for i,entry in enumerate(entries,1):
            self.assertIn('{player "3"}',entry)
            self.assertIn('{tag jc_p2_%d}'%i,entry)

    def test_setup(self):
        root=self.root/'steamapps/common/goh'
        (root/'resource/map').mkdir(parents=True)
        with ZipFile(root/'resource/map/multi.pak','w') as pak:
            pak.writestr('multi/dcg_script.inc',b'{"player" {operation set} {var "enemyid$"} {var "dcg_on$"}}')
        self.assertIn('installed',ensure_installed(root))
        local=root/'mods/JointCommand'
        script=local/'resource'/SCRIPT
        script.write_bytes(b'custom')
        self.assertEqual(ensure_installed(root),'')
        self.assertEqual(script.read_bytes(),b'custom')
        workshop=root.parents[1]/'workshop/content/400750/1234'
        workshop.parent.mkdir(parents=True)
        local.rename(workshop)
        self.assertEqual(ensure_installed(root),'')
        self.assertFalse(local.exists())
