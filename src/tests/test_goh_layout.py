"""Local XML overrides, including moving a live panel to a different column."""
from types import SimpleNamespace
from unittest import TestCase
from xml.etree import ElementTree as ET
from unittest.mock import Mock

from army_view import ArmyView, PAGE, VIEW, LIBRARY
from campaign_layout import read_view
from goh_layout import Layout
from goh_controls import button, caption


def files(entries):
    return SimpleNamespace(layers=[], files={k:(1,) for k in entries},read=entries.__getitem__)


class LayoutTests(TestCase):
    def test_percent_reserves_fixed_columns_and_removes_hidden_rows(self):
        view=Layout(ET.fromstring('''<Layout xmlns="layout"><Content>
          <PercentPanel direction="horizontal" gap="5"><Insets all="5"/><Children>
            <Panel id="left" percent="0.5"><MaxSize x="60"/></Panel>
            <Panel id="middle" percent="0.5"/>
            <Panel id="right"><MaxSize x="40"/><MinSize x="40"/></Panel>
            <Panel id="skip"><Visible value="false"/></Panel>
          </Children></PercentPanel>
        </Content></Layout>'''))
        b=view.arrange(220,100)
        self.assertEqual(b['left'],(5,5,60,90))
        self.assertEqual(b['middle'],(70,5,100,90))
        self.assertEqual(b['right'],(175,5,40,90))
        self.assertNotIn('skip',b)
        self.assertEqual(view.arrange(220,100,hidden={'left'})['middle'],(5,5,165,90))

    def test_docking_overlay_visibility_and_input(self):
        view=Layout(ET.fromstring('''<DockPanel vgap="2"><Children>
            <StackPanel placement="center"><Children>
              <PictureDialog id="under"/>
              <FlowPanel halign="center" valign="bottom" enabled="false"><Children>
                <FrameButton id="submit"><MinSize x="70" y="30"/></FrameButton>
              </Children></FlowPanel></Children></StackPanel>
            <Panel placement="top" id="top"><PreferredSize y="20"/></Panel>
            <Panel placement="bottom" id="removed"><Visibility value="collapsed"/></Panel>
          </Children></DockPanel>'''))
        b=view.arrange(140,100)
        self.assertEqual(b['under'],(0,22,140,78))
        self.assertEqual(b['submit'],(35,70,70,30))
        self.assertIn('submit',view.disabled)
        self.assertNotIn('removed',b)

    def test_grid_wrap_and_absolute_locations(self):
        for tag,attrs in [('GridPanel','cols="2"'),('WrapPanel','')]:
            view=Layout(ET.fromstring(f'<{tag} {attrs} hgap="4" vgap="2"><Children>'
                '<Panel id="a"/><Panel id="b"/><Panel id="c"/>'
                f'</Children></{tag}>'))
            boxes=view.arrange(84,42,measure=lambda el:(40,20))
            self.assertEqual(boxes['c'],(0,22,40,20))
        absolute=Layout(ET.fromstring('<Panel layout="none"><Children><Panel id="a">'
            '<Size x="60" y="10"/><Location x="center" y="end"/></Panel></Children></Panel>'))
        self.assertEqual(absolute.arrange(100,30)['a'],(20,20,60,10))

    def test_components_resolve_from_mount_and_reject_cycles(self):
        view='layout/views/sample.xml'
        item='layout/components/child.xml'
        doc={view:b'<Layout><Content><DialogRef resource="../components/Child.xml"/></Content></Layout>',
             item:b'<Layout><Content><Panel id="value"/></Content></Layout>'}
        self.assertEqual(Layout(read_view(files(doc),view)).arrange(32,20)['value'],(0,0,32,20))
        doc[item]=b'<Layout><Content><DialogRef resource="../views/sample.xml"/></Content></Layout>'
        with self.assertRaises(ValueError):
            read_view(files(doc),view)
        doc[item]=b'<Layout><Content><DialogRef resource="../../outside.xml"/></Content></Layout>'
        doc['outside.xml']=b'<bad/>'
        self.assertIsNone(read_view(files(doc),view).find('.//bad'))

    def test_label_font_and_button_states(self):
        node=ET.fromstring('''<FrameButton><Text key="local/ok" textTransform="toUpper"/>
            <Resource value="/interface/skin/test"/><TextStyle value="s(20)f(custom)c(10 100 255)"/></FrameButton>''')
        canvas=Mock()
        canvas.skin.files.files={}
        self.assertEqual(caption(node,{'local/ok':'yes'}),'YES')
        button(canvas,node,(50,20,100,42),'OK',True,labels={'local/ok':'yes'})
        self.assertEqual(canvas.text.call_args.args[:6],(100,41,'YES',20,'#0a64ff','custom_20'))
        canvas.skin.asset.assert_any_call('skin/test_00.tga')
        button(canvas,node,(50,20,100,42),'OK',False)
        canvas.skin.asset.assert_any_call('skin/test_03.tga')

    def test_reordered_army_panels_bind_drop_targets_and_actions(self):
        data={PAGE:b'''<Layout><Content><PercentPanel direction="vertical"><Children>
             <DialogRef id="inspector" percent="0.3"/><DialogRef id="overview" percent="0.7"/>
             </Children></PercentPanel></Content></Layout>''',
             VIEW:b'''<Layout><Content><DockPanel><Children>
              <FlowPanel placement="top" direction="horizontal" gap="7"><Children>
                <FrameButton id="btn_open_research" enabled="false"/>
                <FrameButton id="btn_buy_reinforcements" visible="false"/>
                <FrameButton id="btn_sell_veterans"/>
              </Children></FlowPanel>
              <PercentPanel direction="horizontal" placement="center"><Children>
               <DialogRef id="stage_container" percent=".25"/>
               <FramedTabPanel id="reinforcements_tabs" percent=".4">
                <Tab id="tab_reinforcements"/><Tab id="tab_airstrikes" visible="false"/>
               </FramedTabPanel>
               <FrameView percent=".35"><Content><DialogRef id="veterans"/></Content></FrameView>
              </Children></PercentPanel></Children></DockPanel></Content></Layout>''',
             LIBRARY:b'''<Layout><Content><PercentPanel direction="horizontal"><Children>
                <FrameView percent=".7"><Content><StackPanel id="display"/></Content></FrameView>
                <FrameView percent=".3"><Content><StackPanel id="pnl_info"/></Content></FrameView>
              </Children></PercentPanel></Content></Layout>'''}
        v=ArmyView(files(data))
        self.assertFalse(v.support)
        self.assertFalse(v.active('btn_open_research'))
        self.assertNotIn('btn_buy_reinforcements',v.boxes)
        self.assertTrue(v.active('btn_sell_veterans'))
        self.assertNotIn('members',v.boxes)
        self.assertLess(v.preview[1],v.panels['stage'][1])
        self.assertEqual([v.target(x,1200) for x in [150,1300,3600]],['stage','store','army'])
        self.assertEqual(v.cards['stage'][-1],4)
        self.assertEqual(v.cards['store'][-1],7)
        self.assertEqual(v.cards['army'][-1],6)
