"""Campaign art, visual hierarchy and skin overrides are stack-local."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile
from PIL import Image

from campaign_dialog import flag_background
from campaign_layout import CreationView, POPUP, VIEW
from catalog import Resources
from goh_ui import Skin
from menu_material import popup_material
from mod_stack import save_stack
from planner_theme import PlannerTheme, VIEW as OVERVIEW


def texture(rgb,size=(7,5)):
    data=BytesIO()
    Image.new("RGB",size,rgb).save(data,format="PNG")
    return data.getvalue()


class MountedMenus(TestCase):
    def setUp(self):
        self.game=Path(self.enterContext(TemporaryDirectory()))/"common/Game"
        self.base=self.game/"mods/Material/resource"
        self.patch=self.game/"mods/Override/resource"
        self.base.mkdir(parents=True)
        self.patch.mkdir(parents=True)
        with ZipFile(self.base/"data.pak","w") as pack:
            pack.writestr("interface/"+POPUP,
                '<Layout><FrameView id="popup_frame" resource="/interface/skin/game/frame/mine">'
                '<Insets all="7"/><HeaderContent><FlowPanel halign="center"><Children>'
                '<StackPanel id="popup_header"/></Children></FlowPanel></HeaderContent>'
                '<StackPanel id="popup_content"><Insets all="11"/></StackPanel></FrameView></Layout>')
            pack.writestr("interface/"+VIEW,
                '<Layout><Content><StackPanel><PreferredSize x="1000" y="600"/>'
                '<Children><PictureDialog id="selected_army" placement="right"/>'
                '<PictureDialog id="selected_enemy_army" placement="left"/>'
                '<FrameView><Content><DockPanel><Children><FlowPanel placement="center" gap="9">'
                '<StaticText id="txt_selected_enemy_army"><TextStyle value="s(32)c(104 127 128)"/></StaticText>'
                '<CheckBox visible="false" id="cb_fog_of_war"/><MenuInputBox id="il_campaign_name"/>'
                '<StackPanel><Children><PictureStateButton id="btn_difficulty_normal" resource="/interface/skin/game/custom"/>'
                '<FlowPanel><Children><StaticText><Text key="difficulty/renamed"/></StaticText></Children></FlowPanel>'
                '</Children></StackPanel></FlowPanel></Children></DockPanel></Content></FrameView>'
                '</Children></StackPanel></Content></Layout>')
            pack.writestr("interface/"+OVERVIEW,
                '<Layout><FramedTabPanel id="reinforcements_tabs" resource="/interface/skin/game/frame/mine"/></Layout>')
            pack.writestr("interface/skin/game/frame/mine/client.tga",texture("red"))
            pack.writestr("interface/skin/game/frame/mine/header.png",texture("blue"))
            pack.writestr("interface/pages/main/dynamic_campaign/selected_army_a.png",texture("red"))
            pack.writestr("interface/pages/main/dynamic_campaign/selected_army_b.png",texture("green"))
            pack.writestr("interface/font/check.fnt",b"first")
        path=self.patch/"interface/skin/game/frame/mine/client.png"
        path.parent.mkdir(parents=True)
        path.write_bytes(texture("orange"))

    def skin(self,menu,patch=True):
        order='"Material" "Override"' if patch else '"Material"'
        files=Resources(self.game,save_stack(order),menu=menu)
        self.addCleanup(files.close)
        skin=Skin(files)
        self.addCleanup(skin.close)
        return skin

    def test_named_layout_visibility_and_sibling_text(self):
        skin=self.skin("create")
        v=CreationView(skin.files)
        self.assertEqual(v.rows(),["enemy","name","difficulty"])
        self.assertEqual((v.width,v.height,v.gap),(1000,600,9))
        self.assertEqual(v.faction_style("txt_selected_enemy_army"),("#687f80",22))
        self.assertTrue(v.popup.centered)
        self.assertEqual(v.popup.margin,18)
        v.labels["difficulty/renamed"]="Tactical"
        self.assertEqual(v.choices("difficulty",{"normal":"Normal"}),{"normal":"Tactical"})
        self.assertEqual(v.art["btn_difficulty_normal"],"skin/game/custom")
        flags=flag_background(skin,"a","b",v)
        self.assertEqual(flags.getpixel((0,300)),(0,128,0,255))
        self.assertEqual(flags.getpixel((999,300)),(255,0,0,255))

    def test_active_stack_controls_every_screen_without_global_cache(self):
        for menu in ("create","load",None):
            for patch,expected in ((True,(255,165,0)),(False,(255,0,0))):
                with self.subTest(menu=menu,patch=patch):
                    skin=self.skin(menu,patch)
                    v=CreationView(skin.files)
                    frame=popup_material(skin,v.popup,43,21)
                    self.assertEqual(frame.getpixel((10,1)),(0,0,255))
                    self.assertEqual(frame.getpixel((41,20)),expected)
                    self.assertEqual(skin.read("font/check.fnt"),b"first")
                    theme=PlannerTheme(skin)
                    self.assertTrue(theme.mounted)
                    self.assertEqual(theme.frame,v.popup.frame)
