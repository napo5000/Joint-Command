from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from zipfile import ZipFile

from PIL import Image

from catalog import DC
from conquest import blocks
from map_preview import region_previews
from operation import generate,missions,settings,strategic_options


class MountedOperation(TestCase):
    def setUp(self):
        home=Path(self.enterContext(TemporaryDirectory()))
        self.base=home/'base/resource'
        self.layer=home/'mod/resource'
        (self.base/'map').mkdir(parents=True)
        self.layer.mkdir(parents=True)
        self.rules={
            DC+'unit_research_a.set':'',DC+'unit_research_b.set':'',
            DC+'values.set':'{Regions {North {AvailableMatchups "a b"}}} '
                            '{GameModes "campaign_siege" "battle_zones" "raid"}',
            DC+'map_points.set':"""{Regions {North {Maps
                {"multi/ice field:campaign_siege"}
                {"multi/camp:raid:3x5"}
                {"multi/mp:battle_zones"}
                {"multi/orphan:campaign_siege"}
                {"multi/undeclared:campaign_other"}
                {"multi/later:campaign_siege"}}}}
                {Duration {Normal {Enablecount 2} {InitiallyConqueredColumns 0}
                    {Landscape {hq_a wood} {point_1_1 wood} {point_1_2 wood} {hq_b wood}}}}""",
            DC+'duration_normal.set':'{Normal {MapSelection "0:1-2 4:3"}}',
            DC+'resources_high.set':"""{High {RiskFactor {Guarded {Rewards 2}} {Extreme {Rewards 4}}}
                {Resources {MP {MapRewards {Depot 500} {Lab 50}}}
                           {AP {MapRewards {Depot 10}}}}}""",
        }
        self.files=SimpleNamespace(layers=[self.base,self.layer],files=self.rules,text=self.rules.__getitem__)
        self.pool=settings(self.files)[2]['north']
        with ZipFile(self.base/'map/multi.pak','w') as archive:
            for entry in self.pool+['multi/undeclared:campaign_other']:
                folder,mode,*_=entry.split(':')
                stem=folder+'/'+mode
                selection=3 if folder=='multi/later' else 1
                archive.writestr(stem+'.info','{maxPlayers 6}{mapSelection %d}'%selection)
                if folder!='multi/orphan':
                    archive.writestr(stem+'.mi','(include "../dcg_script.inc")' if mode=='raid' else '{mission}')
                image=BytesIO()
                Image.new('RGB',(24,24),'red' if mode=='raid' else 'blue').save(image,'PNG')
                archive.writestr(folder+'/preview.png',image.getvalue())

    def test_duration_filters_map_pool_for_region_previews(self):
        previews=region_previews(self.files,{'north':self.pool})
        self.assertEqual(len(previews('north',size='Normal')),2)
        self.rules[DC+'duration_long.set']='{Long {MapSelection "0:3"}}'
        self.assertEqual(missions(self.files,self.pool[:2],'Long'),[])
        self.assertEqual(len(previews('north',size='Long')),1)

    def test_selected_target_uses_custom_rules_and_its_own_preview(self):
        self.assertNotIn('multi/undeclared:campaign_other',self.pool)
        choices=missions(self.files,self.pool,'Normal')
        self.assertEqual([(m.path,m.size) for m in choices],[(self.pool[0],'3x3'),(self.pool[1],'3x5')])
        self.assertEqual(strategic_options(self.files,'high'),(['guarded','extreme'],['depot','lab']))
        def create():
            return generate(self.files,'north','Normal','a','b',14,tier='high',mission=self.pool[1])
        result=create()
        self.assertEqual(result,create())
        points=list(blocks('{all '+result['mapPoints']+'}','all'))
        self.assertIn('{name '+result['selectedMapPoint']+'}',points[1])
        self.assertIn('{gamemode raid}',points[1])
        self.assertIn('{map "multi/camp:raid:3x5"}',points[1])
        for field in ('risk guarded','risk extreme','reward depot','reward lab'):
            self.assertEqual(result['mapPoints'].count('{'+field+'}'),1)
        for hq in (points[0],points[-1]):
            self.assertIn('{reward none}',hq)
        previews=region_previews(self.files,{'north':self.pool})
        self.assertEqual(previews('north',self.pool[1])[0].getpixel((0,0)),(255,0,0))
        self.assertEqual(previews('north',self.pool[0])[0].getpixel((0,0)),(0,0,255))

    def test_mp_or_orphan_or_later_mission_cannot_be_forced(self):
        for path in self.pool[2:]:
            with self.assertRaisesRegex(ValueError,'unavailable'):
                generate(self.files,'north','Normal','a','b',0,mission=path)

    def test_delete_mask_and_loose_override(self):
        (self.layer.parent/'mod.info').write_text('{delete "resource/map/multi/camp/"}')
        path=self.layer/'map/multi/ice field/campaign_siege.info'
        path.parent.mkdir(parents=True)
        path.write_text('{maxPlayers 12}{mapSelection 2}{landscape marsh}{texMod green}')
        choice,=missions(self.files,self.pool,'Normal')
        self.assertEqual((choice.size,choice.landscape,choice.texmod),('6x6','marsh','green'))
