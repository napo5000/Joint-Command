from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from zipfile import ZipFile

from campaign_dialog import CampaignDialog,artwork
from campaign_labels import faction_names,region_names
from campaign_setup import create
from catalog import DC,Resources
from operation import campaign_mods,settings


class ModCampaignTests(TestCase):
    def setUp(self):
        home=self.home=Path(self.enterContext(TemporaryDirectory()))
        (home/'profiles/7').mkdir(parents=True)
        (home/'log').mkdir()
        (home/'log/game.log').write_text('GATES OF HELL - v1.069.0')
        layers=[home/name/'resource' for name in ('base','conversion','patch')]
        for folder in layers:
            folder.mkdir(parents=True)
        self.data={
            DC+'values.set':'''{Regions
                {Europe {AvailableMatchups "sov csa" "csa sov" "sov csa" "sov missing"}}
                {Far-East {AvailableMatchups "sov red-2" "red-2 sov"}}
                {Test {AvailableMatchups "ger rus"}}}''',
            DC+'map_points.set':r'''{Regions
                {Europe {Maps {"multi/new:campaign_capture_the_flag"}}}
                {Far-East {Maps {"multi\new:campaign_capture_the_flag"}}}}
                {Duration {Normal {Enablecount 1} {InitiallyConqueredColumns 0}
                    {Landscape {hq_a "snow"} {point_1_1 "snow"} {hq_b "snow"}}}}''',
            DC+'resources_standard.set':'''{GlobalMaxCP 100} {StageCP 1 2 3 4 5} {SellFactor 0.6}
                {MP {StartVal 123}} {AP {StartVal 456}} {SP {StartVal 7}} {RP {StartVal 8}}''',
            'text/dlg_mp.pot':'msgctxt "mp/army/sov"\nmsgid "Original"',
        }
        for side in ('sov','csa','red-2','ger','rus'):
            self.data[DC+'unit_research_'+side+'.set']='{"squad" 1 1}'
        self.files=SimpleNamespace(layers=layers,mods='"Patch:0" "Conversion:0"',
                                   files={k:(1,) for k in self.data},
                                   text=self.data.__getitem__,read=lambda k:self.data[k].encode())
        with ZipFile(layers[1]/'map.pak','w') as archive:
            archive.writestr('set/multiplayer/units/roster_conquest.set','{units}')
            archive.writestr('map/multi/new/campaign_capture_the_flag.mi','{mission}')
            archive.writestr('map/multi/new/campaign_capture_the_flag.info','{texmod old}')
        path=layers[2]/'map/multi/new/campaign_capture_the_flag.info'
        path.parent.mkdir(parents=True)
        path.write_text('{landscape snow} {texmod "new-camo"}')

    def create(self,army='red-2',enemy='sov'):
        return create(self.home,self.home/'output',self.files,'7','Challenge',army,enemy,
                      'standard','hard',region='far-east',fog=False)

    def test_dialog_only_offers_installed_matchups_and_mapped_regions(self):
        dialog=CampaignDialog.__new__(CampaignDialog)
        dialog.army,dialog.enemy,dialog.region,dialog.size='ger','rus','ostfront','Normal'
        dialog.configure_rules(self.files)
        self.assertEqual(dialog.armies,['sov','csa','red-2'])
        self.assertTrue(dialog.custom_regions)
        self.assertEqual(dialog.available_regions,['europe','far-east'])
        self.assertEqual(dialog.enemies,['csa'])
        self.assertEqual(dialog.sides['sov'],'ORIGINAL')
        dialog.region='far-east'
        dialog.align('region')
        self.assertEqual(dialog.enemy,'red-2')
        dialog.army='csa'
        dialog.align('army')
        self.assertEqual((dialog.region,dialog.enemy),('europe','sov'))

    def test_only_ai_can_use_a_placeholder_tree(self):
        self.data[DC+'unit_research_csa.set']='{tech "defense_level_1" requires "" costs 1 position 1 1}'
        self.assertEqual(settings(self.files)[0]['europe'],[('sov','csa')])

    def test_arrow_order_uses_declared_army_ids(self):
        for code,n in [('sov',3),('csa',1),('red-2',2)]:
            key='set/multiplayer/armies/'+code+'.set'
            self.data[key]='{army {id '+str(n)+'}}'
            self.files.files[key]=(1,)
        dialog=CampaignDialog.__new__(CampaignDialog)
        dialog.army,dialog.enemy,dialog.region,dialog.size='ger','rus','ostfront','Normal'
        dialog.configure_rules(self.files)
        self.assertEqual(dialog.armies,['csa','red-2','sov'])
        self.assertEqual((dialog.army,dialog.enemy),('csa','sov'))

    def test_allies_can_use_foreign_theaters_and_the_ai_nation(self):
        from operation import lobby_sides
        regions=settings(self.files)[0]
        eligible=lobby_sides(self.files,regions,dict(region='far-east',enemyArmy='sov'))
        self.assertEqual(eligible,{'red-2','sov','csa'})

    def test_save_uses_mod_economy_order_and_overridden_map(self):
        save=self.create()
        self.assertEqual(save.info['mods'],self.files.mods)
        self.assertEqual([save.info[k] for k in ('army','enemyArmy','region','duration','fogofwar')],
                         ['red-2','sov','far-east','1','fog_off'])
        self.assertEqual([save.info[k] for k in ('mp','ap','sp','rp')],['123','456','7','8'])
        self.assertEqual(save.info['mapPoints'].count('{texmod new-camo}'),3)
        self.assertIn('multi/new:campaign_capture_the_flag:4x4',save.info['mapPoints'])
        self.assertFalse((self.home/'profiles/7/campaign').exists())

    def test_no_fallback_to_inherited_vanilla_armies_or_maps(self):
        with self.assertRaisesRegex(ValueError,'pairing'):
            self.create('ger','rus')
        self.data[DC+'map_points.set']=self.data[DC+'map_points.set'].replace('new','absent')
        with self.assertRaisesRegex(ValueError,'No installed missions'):
            self.create()
        self.data[DC+'values.set']='{Regions {Nowhere {AvailableMatchups "ger rus"}}}'
        with self.assertRaisesRegex(ValueError,'No playable'):
            settings(self.files)
        self.assertFalse(list(self.home.rglob('*.sav')))

    def test_localized_labels_follow_resource_order(self):
        loc=self.files.layers[2].parent/'localizations'
        loc.mkdir()
        with ZipFile(loc/'default.pak','w') as archive:
            archive.writestr('default/interface/text/desc/dlg_patch.pot',
                'msgctxt "mp/army/sov"\nmsgid "<c(fff)>New name</c>"\n'
                'msgctxt "main_menu2/dynamic_campaign/region_hint_Far-East"\nmsgid "Eastern maps"')
        loose=loc/'default/interface/text'
        loose.mkdir(parents=True)
        (loose/'dlg_extra.pot').write_text('msgctxt "mp/army/red-2"\nmsgid "Second Army"')
        self.assertEqual(faction_names(self.files),{'sov':'New name','red-2':'Second Army'})
        self.assertEqual(region_names(self.files),{'far-east':'Eastern maps'})

    def test_unsupported_mode_does_not_generate_vanilla_missions(self):
        self.data[DC+'values.set']+='{GameModes "alternate_mode"}'
        with self.assertRaisesRegex(ValueError,'capture-the-flag'):
            self.create()

    def test_profile_to_save_preserves_mod_priority(self):
        game=self.home/'common/Game'
        (game/'resource').mkdir(parents=True)
        base=game/'mods/Conversion/resource'
        patch=game/'mods/Patch/resource'
        base.mkdir(parents=True)
        patch.mkdir(parents=True)
        with ZipFile(base/'general.pak','w') as archive:
            for key,data in self.data.items():
                archive.writestr('interface/'+key if key.startswith('text/') else key,data)
            archive.writestr('set/multiplayer/units/roster_conquest.set','{units}')
            archive.writestr('map/multi/new/campaign_capture_the_flag.mi','{mission}')
            archive.writestr('map/multi/new/campaign_capture_the_flag.info','{landscape snow}')
        with ZipFile(patch/'addon.pak','w') as archive:
            archive.writestr('interface/text/extra.pot','msgctxt "mp/army/sov"\nmsgid "Patched"')
            key=DC+'resources_standard.set'
            archive.writestr(key,self.data[key].replace('123','9001'))
        (self.home/'profiles/7/options.set').write_text('{mods "Conversion:123" "Patch:456"}')
        self.files=Resources(game,campaign_mods(self.home,'7'),menu='create')
        self.addCleanup(self.files.close)
        self.assertEqual(faction_names(self.files)['sov'],'Patched')
        save=self.create()
        self.assertEqual(save.info['mods'].split(),['"Patch:0"','"Conversion:0"'])
        self.assertEqual(save.info['mp'],'9001')

    def test_flag_from_later_layer_wins_across_formats(self):
        skin=SimpleNamespace(files=self.files,asset=lambda path:path)
        self.files.files.update({'flag.tga':(1,), 'flag.dds':(2,)})
        self.assertEqual(artwork(skin,'flag'),'flag.dds')
        self.assertIsNone(artwork(skin,'base_region',mounted_only=True))

    def test_mounted_layout_filters_controls_and_keeps_labels_and_order(self):
        from campaign_layout import VIEW
        self.data[VIEW]='''<Layout xmlns="urn:test"><Children>
            <PictureStateButton id="btn_difficulty_hard"><Resource value="/interface/skin/game/alt"/></PictureStateButton>
            <PictureStateButton id="btn_difficulty_normal"><Text key="difficulty/normal"/></PictureStateButton>
            <PictureStateButton id="btn_difficulty_easy"><!-- Unused --></PictureStateButton>
            <FlowPanel visible="false"><CheckBox id="cb_fog_of_war"/></FlowPanel>
            <PictureStateButton id="btn_resources_low"><Text key="resources/low"/></PictureStateButton>
            <PictureStateButton id="btn_resources_standard"><Text key="resources/standard"/></PictureStateButton>
            <PictureStateButton id="btn_duration_normal"><Text key="duration/normal"/></PictureStateButton>
        </Children></Layout>'''
        self.files.files[VIEW]=(2,)
        self.data['text/dlg_mp.pot']+='\nmsgctxt "difficulty/hard"\nmsgid "Veteran"'
        dialog=CampaignDialog.__new__(CampaignDialog)
        dialog.army,dialog.enemy,dialog.region,dialog.size='sov','csa','europe','Normal'
        dialog.configure_rules(self.files)
        self.assertEqual(list(dialog.difficulties.items()),[('hard','Veteran'),('normal','Normal')])
        self.assertEqual(dialog.tiers,{'standard':'Medium'})
        self.assertEqual(dialog.lengths,{'Normal':'Medium'})
        self.assertFalse(dialog.view.has('cb_fog_of_war'))
        self.assertEqual(dialog.view.art['btn_difficulty_hard'],'skin/game/alt')
