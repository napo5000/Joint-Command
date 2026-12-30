"""Offscreen Load Conquest hit tests with synthetic campaigns."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from PIL import Image
from campaign_dialog import CampaignDialog
from save_browser import LOAD_VIEW


XML=b"""<Layout xmlns="urn:test"><Content>
<PercentPanel direction="horizontal" gap="28"><Children>
<DockPanel percent="0.55"><Children>
<StackPanel id="pnl_info" placement="center"/>
<DockPanel placement="top"><Children>
<MenuTextButton id="btn_load" placement="left"><PreferredSize x="142" y="48"/>
<Text value="Resume"/></MenuTextButton>
<MenuTextButton id="btn_delete" placement="right"/>
</Children></DockPanel></Children></DockPanel>
<FrameView percent="0.45"><Insets all="40"/>
<Content><ListBox id="lb_saves"/></Content></FrameView>
</Children></PercentPanel></Content></Layout>"""


class BrowserTests(TestCase):
    def browser(self,xml=XML):
        d=CampaignDialog.__new__(CampaignDialog)
        files=SimpleNamespace(files={LOAD_VIEW:(1,)} if xml else {},layers=[],read=lambda key:xml)
        d.configure_browser(files)
        d.skin=Mock(files=files)
        d.skin.face.return_value=Image.new('RGBA',(1,1))
        d.popup=SimpleNamespace(frame='test')
        d.app=SimpleNamespace(profiles=['1'])
        d.factor,d.ox,d.oy=.73,23,17
        d.saves=[Path(str(i)+'.sav') for i in range(40)]
        d.first=d.slot=0
        d.info_rows=[('Mission','Test')]
        d.notice=''
        d.confirm_delete=False
        d.hover=None
        d.root_path=Path('unused')
        def draw():
            d.actions={}
            with patch('save_browser.backdrop',return_value=None):
                d.draw_browser()
        d.draw=draw
        draw()
        return d

    def test_reordered_panels_and_scaled_hit_areas(self):
        d=self.browser()
        self.assertEqual(d.actions['continue'][:4],(26,72,142,48))
        self.assertEqual(d.actions['delete'][:4],(377,72,100,48))
        self.assertEqual(d.captions['btn_load'],'RESUME')
        self.assertEqual(d.boxes['lb_saves'],(545,112,289,448))
        self.assertEqual(d.rows,16)
        for key,(x,y,w,h,_) in d.actions.items():
            for px,py in [(d.u(x),d.u(y)),(d.u(x+w)-1,d.u(y+h)-1)]:
                self.assertEqual(d.hit(SimpleNamespace(x=d.ox+px,y=d.oy+py)),key)
        d.scroll_saves(SimpleNamespace(delta=-120))
        self.assertEqual(d.first,3)
        for y,first in [(559,24),(112,0)]:
            d.drag_scroll(SimpleNamespace(y=d.oy+d.u(y)))
            self.assertEqual(d.first,first)
            self.assertIn(('save',first+15),d.actions)

    def test_confirmation_reuses_docked_controls(self):
        d=self.browser(None)
        load=d.actions['continue'][:4]
        d.actions['delete'][-1]()
        self.assertTrue(d.confirm_delete)
        self.assertNotIn('continue',d.actions)
        self.assertEqual(d.actions['cancel'][:4],load)
        with patch.object(d,'move_selection') as move:
            d.actions['cancel'][-1]()
            move.assert_called_once_with(0)

    def test_disabled_and_hidden_controls_have_no_hits(self):
        d=self.browser(XML.replace(b'placement="top"',b'placement="top" enabled="false"'))
        self.assertNotIn('continue',d.actions)
        self.assertNotIn('delete',d.actions)
        d=self.browser(XML.replace(b'<FrameView ',b'<FrameView visible="false" '))
        self.assertEqual(set(d.actions),{'close'})
        with patch('campaign_dialog.Save') as save:
            d.submit()
            save.assert_not_called()
