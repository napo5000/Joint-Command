from types import SimpleNamespace
from unittest import TestCase

from planner_theme import PlannerTheme, VIEW


class PlannerThemeTests(TestCase):
    def theme(self,xml):
        files=SimpleNamespace(mods=True,read=lambda path:xml,files={
            VIEW:(1,), 'skin/sample/resource_cp.tga':(1,),
            'skin/sample/resource_cp.png':(2,), 'pages/main/resource_cp.tga':(0,),
            'pages/main/resource_mp.dds':(1,)})
        return PlannerTheme(SimpleNamespace(files=files,asset=lambda path:path if path in files.files else None))

    def test_separate_stage_counter_and_mounted_icons(self):
        theme=self.theme(b'''<Layout xmlns="game"><Children>
            <StaticText id="available_cp"><TextStyle value="s(24)c(237 241 233)"/></StaticText>
            <PictureDialog resource="/interface/skin/sample/resource_cp"/>
            <StaticText id="available_stage_cp"/>
            <PictureDialog resource="/interface/pages/main/resource_cp"/>
            <Text key="main_menu2/dynamic_campaign/veterans" textFormat="c(A4D7D8)"/>
            <DialogRef id="stage_container"><ScrollableHeader buttonResourcePath="/interface/skin/tabs"/></DialogRef>
            </Children></Layout>''')
        self.assertEqual(theme.icons['cp'],'skin/sample/resource_cp.png')
        self.assertEqual(theme.icons['stage_cp'],'pages/main/resource_cp.tga')
        self.assertIsNone(theme.icons['rp'])
        self.assertEqual(theme.colors,{'cp':'#edf1e9','veterans':'#A4D7D8'})
        self.assertEqual(theme.tabs,'skin/tabs')

    def test_bad_layout_preserves_default_resource_paths(self):
        for xml in (b'<broken',b'<!DOCTYPE Layout><Layout/>'):
            theme=self.theme(xml)
            self.assertEqual(theme.icons['mp'],'pages/main/resource_mp.dds')
            self.assertEqual(theme.icons['cp'],'pages/main/resource_cp.tga')
