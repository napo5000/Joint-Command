from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from zipfile import ZipFile
from conquest import Save, join, split, install, wrap, refs, MID


class TestCommand(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(prefix='joint-command-test-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.host = self.fixture('usa', 7)
        self.guest = self.fixture('eng', 2)

    def fixture(self, faction, points):
        path = self.root / (faction+'.sav')
        info = ('{saveinfo {version 9}{gameVersion "1.067.0"}{seed 15}{army '+faction+
                '}{enemyArmy ger}{playedGames 0}{mapPoints { {name test} }}'
                '{unlockedResearch {"'+faction+'_tech"} {"reinforcement_stage_2"}}'
                '{mp 190.25}{ap '+str(points*100)+'}{sp 1}{rp '+str(points)+'}}')
        scene = wrap('campaign', [
            '{Entity "'+faction+'_tank" 0x8000 {MID 1}}',
            '{Human "crew" 0x8001 {MID 2}}','{Link 0x8001 {0x8000 "driver"}}',
            '{Inventory 0x8001 {box {item "ammo"}}}', '{Tags "_user" "player" 0x8001}',
            '{Entity "reserve" 0xf002 {MID 3}}','{Human "scout" 0x8033 {MID 4}}',
            '{Entity "plane" 0xa123 {MID 5}}',
            '{CampaignSquads {"'+faction+'_tank" "stage_1" 0x8000 0x8001 0xffffffff}'
            '{"reserve" "" 0xf002}{"scout" "stage_2" 0x8033}{"plane" "stage_specials" 0xa123}}'])
        with ZipFile(path,'x') as z:
            z.writestr('status',info)
            z.writestr('campaign.scn',scene)
            z.writestr('point_1_2',b'\0map')
        return Save(path)

    def test_round(self):
        originals = [s.path.read_bytes() for s in (self.host,self.guest)]
        path = join(self.host,self.guest,self.root)
        battle = Save(path)
        state = path.with_name('commanders.json')
        self.assertEqual([r[1] for r in battle.army.rows],[1,2,1,2])
        self.assertEqual(len(refs(battle.army.text())),6)
        self.assertEqual(len(set(MID.findall(battle.army.text()))),6)
        self.assertIn('reinforcement_stage_2',battle.info['unlockedResearch'])
        with self.assertRaises(ValueError):
            split(battle,state,self.root,[])
        battle.info.update(playedGames='1',mp='481',rp='11',ap='1000')
        battle.army = battle.army.subset([1,None,1,2])
        battle.army.rows.append(('capture',0,' 0xf002'))
        battle.army.parts.append('{Entity "capture" 0xf002 {MID 3}}')
        with self.assertRaises(ValueError):
            split(battle,state,self.root,[1])
        a,b = map(Save,split(battle,state,self.root,[]))
        self.assertEqual([r[0] for r in a.army.rows],['usa_tank','capture','reserve','plane'])
        self.assertEqual([r[0] for r in b.army.rows],['eng_tank','scout','reserve','plane'])
        self.assertEqual((a.info['rp'],b.info['rp'],a.info['ap'],b.info['ap']),('8','3','750','250'))
        self.assertEqual((a.info['mp'],b.info['mp']),('241.25','241.25'))
        for saved,old in [(a,self.host),(b,self.guest)]:
            self.assertEqual(saved.info['unlockedResearch'],old.info['unlockedResearch'])
            self.assertEqual(saved.info['army'],old.info['army'])
            self.assertEqual(saved.files,self.host.files)
            self.assertIn('{Link ',saved.army.text())
            self.assertIn('{Inventory ',saved.army.text())
        self.assertEqual(originals,[s.path.read_bytes() for s in (self.host,self.guest)])
        join(a,b,self.root)
        install(path,self.root)
        with self.assertRaises(FileExistsError):
            install(path,self.root)

    def test_personal_stages(self):
        for save in (self.host,self.guest):
            for n in range(3,6):
                ident = hex(0x9000+n)
                save.army.rows.append(('scout',n,' '+ident))
                save.army.parts.append('{Human "scout" '+ident+'}')
        for picks in [(None,None),(3,5),(2,4)]:
            path = join(self.host,self.guest,self.root,picks)
            result = Save(path)
            self.assertEqual([r[1] for r in result.army.rows],
                             [1,2,3,4,5]*2 if picks[0] is None else [1,picks[0],1,picks[1]])
            result.info.update(playedGames='1',mods='"JointCommandCapacity:0"')
            result.army.rows.reverse()
            for f in split(result,path.with_name('commanders.json'),self.root,[]):
                recovered = Save(f)
                self.assertNotIn('mods',recovered.info)
                self.assertEqual(sorted(r[1] for r in recovered.army.rows),list(range(7)))

    def test_incompatible(self):
        with self.assertRaises(ValueError):
            join(self.host,self.host,self.root)
        self.guest.info['enemyArmy']='rus'
        with self.assertRaises(ValueError):
            join(self.host,self.guest,self.root)


if __name__ == '__main__':
    main()
