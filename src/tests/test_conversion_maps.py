from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from zipfile import ZipFile

from PIL import Image

from catalog import DC,Resources
from joint_orders import build,identify,mission_overlays
from map_preview import region_previews
from operation import settings,generate


class ConversionMaps(TestCase):
    def setUp(self):
        self.game=Path(self.enterContext(TemporaryDirectory()))/'steamapps/common/game'
        self.layer=self.game/'mods/example/resource'
        self.layer.mkdir(parents=True)
        self.mods='"example:0"'
        self.mode='campaign_capture_the_flag'
        self.mission='multi/north/ice field:'+self.mode
        self.folder='map/multi/north/ice field/'
        with ZipFile(self.layer/'maps.pak','w') as pak:
            pak.writestr(self.folder+self.mode+'.info','{landscape winter}{texMod white}')
            pak.writestr(self.folder+self.mode+'.mi',
                         '(include "../dcg_script.inc")\n(include "../dcg_vars.inc")')
            pak.writestr(self.folder+'preview.ebm','{ reference "/texture/missions/preview/multi/ice" }')
            pak.writestr('map/multi/north/dcg_vars.inc','custom')
            pak.writestr('map/multi/north/extra/battle_zones.info','{landscape wood}')

    def test_padded_paths_and_mission_metadata(self):
        rules={DC+'values.set':'{Regions {North {AvailableMatchups "a b"}}}',
               DC+'unit_research_a.set':'',DC+'unit_research_b.set':'',
               DC+'map_points.set':r'''{Regions {North {Maps
                    {"multi\north\Ice Field  :campaign_capture_the_flag"}
                    {"multi/north/ice field:campaign_capture_the_flag"}
                    {"multi/north/extra:battle_zones"}}}}
                    {Duration {Normal {Enablecount 1} {InitiallyConqueredColumns 0}
                    {Landscape {hq_a "wood"} {point_1_1 "winter"} {hq_b "wood"}}}}'''}
        files=SimpleNamespace(layers=[self.game/'resource',self.layer],files=rules,text=rules.__getitem__)
        self.assertEqual(settings(files)[2],{'north':[self.mission]})
        points=generate(files,'north','Normal','a','b','1')['mapPoints']
        for field in ('{map "'+self.mission+':4x4"}','{landscape winter}','{texmod white}'):
            self.assertEqual(points.count(field),3)

    def test_preview_reference_and_loose_texture_override(self):
        folder=self.layer/'texture'
        folder.mkdir()
        with ZipFile(folder/'missions.pak','w') as pak:
            data=BytesIO()
            Image.new('RGB',(64,36),'red').save(data,'DDS')
            pak.writestr('missions/preview/multi/ice.dds',data.getvalue())
        files=Resources(self.game,self.mods,menu='create')
        self.addCleanup(files.close)
        previews=region_previews(files,{'north':[self.mission]})
        self.assertEqual(previews('north')[0].getpixel((0,0)),(255,0,0))
        self.assertEqual(previews('absent'),[])
        loose=folder/'missions/preview/multi/ice.dds'
        loose.parent.mkdir(parents=True)
        Image.new('RGB',(64,36),'blue').save(loose)
        updated=Resources(self.game,self.mods,menu='create')
        self.addCleanup(updated.close)
        self.assertEqual(region_previews(updated,{'n':[self.mission]})('n')[0].getpixel((0,0)),(0,0,255))

    def base_scripts(self):
        folder=self.game/'resource/map'
        folder.mkdir(parents=True)
        with ZipFile(folder/'multi.pak','w') as pak:
            pak.writestr('multi/dcg_script.inc','{"player" {operation set} "enemyid$" "dcg_on$"}')
            pak.writestr('multi/dcg_vars.inc','vars')
            pak.writestr('multi/dcg_functions.inc','functions')

    def test_deleted_pilots_keep_links_and_restored_breeds(self):
        self.base_scripts()
        (self.layer.parent/'mod.info').write_text('{delete "resource/set/breed/mp/old/"}')
        path=self.layer/self.folder/(self.mode+'.mi')
        path.parent.mkdir(parents=True)
        path.write_bytes(b'''{mission {Human "" 0x1}
            {Human "mp/old/pilot" 0x2} {Human "mp/new/pilot" 0x3}
            {Link 0x2 {0x4 "driver"}} {Tags "pilot" 0x2}
            {Inventory 0x2 {box {item "old" {cell 1 2}}}}
            {Inventory 0x3 {box {item "keep"}}}}''')
        key=self.folder+self.mode+'.mi'
        result=mission_overlays(self.game,self.mods)[key]
        self.assertIn(b'{Human "" 0x2}',result)
        self.assertIn(b'{Link 0x2 {0x4 "driver"}} {Tags "pilot" 0x2}',result)
        self.assertIn(b'{Human "mp/new/pilot" 0x3}',result)
        self.assertNotIn(b'{item "old"',result)
        self.assertIn(b'{item "keep"}',result)
        restored=self.layer/'set/breed/mp/old/pilot.set'
        restored.parent.mkdir(parents=True)
        restored.write_text('{breed}')
        self.assertNotIn(key,mission_overlays(self.game,self.mods))

    def test_forward_only_missing_shared_scripts(self):
        self.base_scripts()
        package=build(self.game,self.mods,self.game/'mods')
        nested=package/'resource/map/multi/north'
        self.assertEqual([p.name for p in nested.iterdir()],['dcg_script.inc'])
        alias=nested/'dcg_script.inc'
        self.assertEqual(alias.read_text().strip(),'(include "../dcg_script.inc")')
        self.assertTrue(identify(self.game,self.mods)[0])
        alias.write_text('changed')
        self.assertFalse(identify(self.game,self.mods)[0])
