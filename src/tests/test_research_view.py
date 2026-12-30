import os
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock
from PIL import Image

from catalog import Resources
from goh_ui import RED, Skin, Surface
from planner import Planner
from planner_theme import PlannerTheme
from research_view import CONTENT, ResearchView, VIEW


XML=b'''<Layout xmlns="test"><Content><DockPanel><Insets left="30" right="42"/>
<Children>
  <StackPanel placement="center"><Children>
    <FrameView resource="/interface/skin/test/frame" header="false"/>
    <ScrollPane id="scrollPane"><Insets all="10" top="17"/>
      <ScrollBars horizontal="never"/>
      <Children><ScrollableContent><Children>
        <DialogRef id="linesContainer" visible="false"/><DialogRef id="unitsContainer"/>
      </Children></ScrollableContent></Children>
    </ScrollPane>
  </Children></StackPanel>
  <DockPanel placement="bottom"><Children>
    <FrameButton id="btn_clear" placement="right" visible="false"/>
    <FrameButton id="btn_research" placement="left"><PreferredSize x="250" y="44"/>
      <Resource value="/interface/skin/test/confirm"/></FrameButton>
    <FlowPanel direction="horizontal" halign="center" valign="center"><Children>
      <StaticText id="available_rp"><TextStyle value="s(15)c(120 121 122)"/></StaticText>
      <PictureDialog resource="/interface/pages/test/icon"/>
    </Children></FlowPanel>
  </Children></DockPanel>
</Children></DockPanel></Content></Layout>'''


def view(xml=XML):
    return ResearchView(SimpleNamespace(files={VIEW:(1,)} if xml else {},read=lambda k:xml))


class ResearchViewTests(TestCase):
    def test_layout_scroll_region_and_policy(self):
        v=view()
        x,y,w,h=CONTENT
        self.assertEqual(v.viewport,(x+80,y+34,w-184,h-142))
        self.assertEqual(v.boxes['btn_research'],(x+60,y+h-88,500,88))
        self.assertNotIn('btn_clear',v.boxes)
        self.assertIn('linesContainer',v.hidden)
        coords,limits=v.graph({'far':{'pos':(30.5,20)}})
        self.assertEqual(coords['far'][0]-limits['horizontal'],v.viewport[2]-110)
        self.assertEqual(coords['far'][1]-limits['tree'],v.viewport[3]-137)
        (box,data),=v.tracks(limits)
        self.assertEqual(box,(x+w-104,y+34,28,h-142))
        self.assertEqual(data,('tree',box[1],box[3],False))

    def test_art_text_and_clicks_share_the_arranged_boxes(self):
        v=view()
        p=Mock(remaining=1)
        p.a.skin.files.files={}
        v.controls(p,'Cost: 1/2',True)
        box=v.boxes['btn_research']
        p.hit.assert_called_once_with(*box,'Research selected',p.apply_research)
        p.a.skin.asset.assert_any_call('skin/test/confirm_00.tga')
        p.a.skin.asset.assert_any_call('pages/test/icon.tga')
        self.assertEqual(p.a.picture.call_args_list[0].args[1:],box)
        self.assertEqual(p.a.picture.call_args.args[1:],v.boxes['icon'])
        self.assertEqual(p.a.text.call_args.args[3:5],(30,'#78797a'))
        p.hit.reset_mock()
        p.remaining=-1
        v.controls(p,'Cost: 3/2',True)
        self.assertEqual(p.a.text.call_args.args[4],RED)
        p.hit.assert_not_called()
        p.remaining=2
        view(XML.replace(b'placement="bottom"',b'placement="bottom" enabled="false"')).controls(p,'2',True)
        p.hit.assert_not_called()

    def test_missing_invalid_and_hidden(self):
        for xml in (None,b'<broken',b'<!DOCTYPE Layout><Layout/>',b'<Layout/>'):
            self.assertEqual(view(xml).viewport,(305,179,3195,1858))
        hidden=view(XML.replace(b'id="scrollPane"',b'id="scrollPane" visible="false"'))
        self.assertEqual(hidden.viewport[2:],(0,0))
        self.assertEqual(hidden.graph({'a':{'pos':(0,0)}})[0],{})
        self.assertEqual(view().graph({})[1],{'horizontal':0,'tree':0})

    def test_banner_visible_through_translucent_client(self):
        v=view(XML.replace(b'<FrameView',b'<PictureDialog id="banner" resource="/interface/pages/map"/><FrameView'))
        art={'pages/map.png':Image.new('RGBA',(2,2),'red'),
             'skin/test/frame/client.tga':Image.new('RGBA',(2,2),(0,0,255,128))}
        skin=SimpleNamespace(files=SimpleNamespace(files={}),asset=art.get)
        a=Surface(skin,.25)
        v.background(a,SimpleNamespace(mounted=False))
        self.assertEqual(a.img.getpixel((480,270)),(127,0,128))
        view(None).background(a,SimpleNamespace(mounted=True,frame='skin/test/frame'))

    @skipUnless(os.getenv('JC_PARSER_GAME_ROOT'),'requires installed game and Code:X')
    def test_mounted_research_overlay(self):
        for mod in ('','"mod_3261086933" "mod_2897299509"'):
            with self.subTest(mod=mod):
                files=Resources(Path(os.environ['JC_PARSER_GAME_ROOT']),mod)
                self.addCleanup(files.close)
                self.assertIn(VIEW,files.files)
                skin=Skin(files)
                self.addCleanup(skin.close)
                p=object.__new__(Planner)
                p.files,p.skin,p.theme=files,skin,PlannerTheme(skin)
                p.a=Surface(skin,.375)
                p.hits,p.pending,p.known,p.notice=[],['a'],set(),''
                p.offset={'horizontal':99999,'tree':99999}
                p.model=SimpleNamespace(info={'rp':'4'},research_plan=lambda keys:(keys,Decimal(1)),
                                        tech={'a':{'pos':(30,30)}})
                p.research_screen()
                self.assertEqual(p.tree_view.viewport,(330,178,3180,1828))
                self.assertEqual(p.offset,p.limits)
                hits={hit[4]:hit for hit in p.hits}
                self.assertEqual(hits['Close'][5],p.cancel)
                for name,key in [('Unselect all','btn_clear'),('Research selected','btn_research')]:
                    self.assertEqual(hits[name][:4],p.tree_view.boxes[key])
                self.assertEqual(sum(hit[4]=='scroll' for hit in p.hits),2)
                p.hits,p.tree_canvas=[],True
                p.model.info['rp']='0'
                p.research_screen(overlay=True)
                self.assertNotIn('Research selected',[h[4] for h in p.hits])
