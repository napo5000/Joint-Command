from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from campaign_setup import create
from catalog import BASE, DC, NO_CONQUEST, Resources, catalog, require_conquest
from conversion import MP, multiplayer_armies
from mod_stack import save_stack
from operation import settings
from ui_sandbox import Sandbox


class ConquestSupport(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory()))
        self.game=self.home/'common/Game'
        self.native(self.game/'resource','old','other')
        mod=self.game/'mods/Frontier/resource'
        self.write(mod,MP+'common.set',self.roster('red','blue'))
        for side in ('red','blue'):
            self.write(mod,f'set/multiplayer/armies/{side}.set','{army}')
        self.mods=save_stack('"Frontier"')

    def write(self,root,key,data):
        path=root/key
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(data,encoding='utf8')

    def roster(self,*sides):
        return '{units '+''.join('{"line(%s)" {content "mp/%s"}}'%(s,s) for s in sides)+'}'

    def native(self,root,a,b):
        self.write(root,DC+'values.set','{Regions {north {AvailableMatchups "%s %s"}}}'%(a,b))
        self.write(root,DC+'map_points.set','{Regions {north {Maps {"multi/n:campaign_capture_the_flag"}}}}'
                   '{Duration {Normal {Enablecount 2}}}')
        for side in (a,b):
            self.write(root,DC+f'unit_research_{side}.set','{"line(%s)" costs 0 position 0 0}'%side)
            self.write(root,BASE+f'units_{side}.set',self.roster(side))

    def mount(self,menu=None):
        files=Resources(self.game,self.mods,menu=menu)
        self.addCleanup(files.close)
        return files

    def test_inherited_campaign_cannot_enable_multiplayer_only_armies(self):
        menu=self.mount('create')
        self.assertEqual(multiplayer_armies(menu)[0],{'red','blue'})
        self.assertIn(DC+'unit_research_old.set',menu.files)
        with self.assertRaisesRegex(ValueError,NO_CONQUEST):
            settings(menu)
        with self.assertRaisesRegex(ValueError,NO_CONQUEST):
            create(self.home,self.home/'out',menu,'1','Test','red','blue','standard','normal')
        self.assertFalse((self.home/'out').exists())
        resumed=self.mount()
        with self.assertRaisesRegex(ValueError,NO_CONQUEST):
            catalog(resumed,dict(army='red',enemyArmy='blue'))
        for files in (menu,resumed):
            self.assertFalse(hasattr(files,'conversion_pack'))
            self.assertFalse(hasattr(files,'conversion_players'))

    def test_sandbox_sample_with_mods_enabled(self):
        manager=SimpleNamespace(Resources=Resources,game_root=lambda:self.game)
        lab=SimpleNamespace(reset=lambda:None,m=manager,mods=self.mods)
        with self.assertRaisesRegex(ValueError,NO_CONQUEST):
            Sandbox.sample(lab)

    def test_unrelated_balance_patch_does_not_supply_conquest(self):
        patch=self.game/'mods/Balance/resource'
        self.write(patch,DC+'unit_research_old.set','{"line(old)" costs 1 position 0 0}')
        self.write(patch,BASE+'units_old.set',self.roster('old'))
        self.mods=save_stack('"Frontier" "Balance"')
        with self.assertRaisesRegex(ValueError,NO_CONQUEST):
            settings(self.mount('create'))

    def test_native_addon_enables_declared_matchup(self):
        self.native(self.game/'mods/Campaign/resource','red','blue')
        self.mods=save_stack('"Frontier" "Campaign"')
        for menu in ('create',None):
            with self.subTest(menu=menu):
                files=self.mount(menu)
                self.assertIsNone(multiplayer_armies(files))
                require_conquest(files)
                self.assertEqual(settings(files)[0],{'north':[('red','blue')]})
