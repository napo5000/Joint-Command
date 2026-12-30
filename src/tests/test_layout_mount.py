"""Interface layouts use the same effective layer in every campaign screen."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from campaign_layout import read_view
from catalog import Resources
from goh_ui import Skin
from mod_stack import save_stack


PAGE='layout/pagedynamiccampaign.xml'
OVERVIEW='layout/views/dynamiccampaignoverview.xml'
COMPONENT='layout/views/scene/component/gamecampaignpointsview.xml'
VIEWS=(PAGE,OVERVIEW,COMPONENT,*('layout/views/'+name+'.xml' for name in (
    'dynamiccampaignresearchtree','dynamiccampaigncreate','menupopupdialogview',
    'multiplayerlibraryview','menuloadgameview','loadgameview','savegameview')))


class LayoutMountTests(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))/'common/Game'
        self.first=self.root/'mods/First/resource'
        self.last=self.root/'mods/Last/resource'
        for folder in (self.root/'resource/interface',self.first/'interface/layout/views',self.last):
            folder.mkdir(parents=True)
        with ZipFile(self.root/'resource/interface/interface.pak','w') as pack:
            for key in VIEWS:
                pack.writestr(key.upper(),b'<Base/>')
            pack.writestr('skin/game/unused.png',b'unmounted')

    def test_vanilla_layouts_without_indexing_art(self):
        for menu in (None,'create','load'):
            with self.subTest(menu=menu), closing(Resources(self.root,None,menu=menu)) as files:
                self.assertEqual(set(files.files),set(VIEWS))
                for key in VIEWS:
                    self.assertEqual(read_view(files,key).tag,'Base')

    def test_nested_pack_loose_replacement_and_masks(self):
        with ZipFile(self.first/'interface/layout/views/patch.pak','w') as pack:
            pack.writestr('DynamicCampaignOverview.xml',b'<First/>')
            pack.writestr(PAGE,b'<First/>')
            pack.writestr('interface/'+COMPONENT,b'<First/>')
        (self.last.parent/'mod.info').write_text(
            '{delete "resource/interface/layout/views/scene/"}\n'
            '{delete "resource/interface/layout/PageDynamicCampaign.xml"}')
        with ZipFile(self.last/'ui.pak','w') as pack:
            pack.writestr('interface/'+PAGE,b'<Packed/>')
        loose=self.last/'interface/layout/PageDynamicCampaign.xml'
        loose.parent.mkdir(parents=True)
        loose.write_bytes(b'<Loose/>')
        for menu in (None,'create','load'):
            for order in ('"First" "Last"','"Last" "First"'):
                with self.subTest(menu=menu,order=order), closing(
                        Resources(self.root,save_stack(order),menu=menu)) as files, closing(Skin(files)) as skin:
                    self.assertEqual(skin.read(OVERVIEW),b'<First/>')
                    if order.endswith('"Last"'):
                        self.assertEqual(skin.read('/interface/'+PAGE),b'<Loose/>')
                        self.assertNotIn(COMPONENT,files.files)
                        self.assertIsNone(read_view(files,COMPONENT))
                        with self.assertRaises(KeyError):
                            skin.read('interface/'+COMPONENT)
                    else:
                        self.assertEqual(skin.read(PAGE),b'<First/>')
                        self.assertEqual(skin.read(COMPONENT),b'<First/>')

    def test_layout_changes_leave_gameplay_digest_unchanged(self):
        rules=self.first/'set/stuff/item'
        rules.parent.mkdir(parents=True)
        rules.write_bytes(b'item')
        with closing(Resources(self.root,'"First"')) as files:
            before=files.gameplay_id
        (self.first/'interface'/PAGE).write_bytes(b'<Patch/>')
        with closing(Resources(self.root,'"First"')) as files:
            self.assertEqual(files.read(PAGE),b'<Patch/>')
            self.assertEqual(files.gameplay_id,before)
