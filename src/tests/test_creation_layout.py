"""Create Conquest layout and hit testing, without a display or game profile."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from campaign_dialog import CampaignDialog
from campaign_layout import CreationView, VIEW, creation_boxes


XML=b'''<Layout><Content><StackPanel><PreferredSize x="1000" y="540"/><Children>
<FlowPanel halign="center"><Children><FrameView><Content><DockPanel><Children>
<FlowPanel placement="center" gap="12" halign="stretch"><Insets left="20" right="10"/><Children>
<DockPanel><Children>
<FlowPanel placement="left"><PreferredSize x="210"/><Children>
<StaticText><Text key="main_menu2/dynamic_campaign/choose_name" textTransform="toUpper"
 textFormat="s(20)c(12 34 56)"/></StaticText></Children></FlowPanel>
<MenuInputBox id="il_campaign_name" placement="center"><PreferredSize y="38"/></MenuInputBox>
</Children></DockPanel>
<FlowPanel id="fp_regions" direction="horizontal" gap="13" halign="center"/>
<FlowPanel direction="horizontal" gap="19" halign="right"><Children>
<StackPanel><Children><PictureStateButton id="btn_difficulty_hard" resource="/interface/test"/>
<FlowPanel halign="center" valign="center"><Children><StaticText><Text key="difficulty/hard"
 textFormat="c(1 2 3)"/></StaticText></Children></FlowPanel></Children></StackPanel>
<StackPanel><Children><PictureStateButton id="btn_difficulty_unused"/></Children></StackPanel>
<PictureStateButton id="btn_difficulty_easy"><PreferredSize x="80" y="42"/></PictureStateButton>
</Children></FlowPanel>
<CheckBox id="cb_fog_of_war" visible="false"/>
</Children></FlowPanel>
<FlowPanel placement="bottom" direction="horizontal" halign="left"><Children>
<TextButton id="btn_create_campaign"><MinSize x="210" y="48"/></TextButton></Children></FlowPanel>
</Children></DockPanel></Content></FrameView></Children></FlowPanel>
</Children></StackPanel></Content></Layout>'''


def view(xml=XML):
    files=SimpleNamespace(layers=[],files={VIEW:(1,)} if xml else {},read=lambda key:xml)
    return CreationView(files)


class CreateLayoutTests(TestCase):
    def test_live_geometry_matches_draw_and_hit_at_fractional_scale(self):
        d=CampaignDialog.__new__(CampaignDialog)
        v=view()
        skin=Mock()
        skin.asset.return_value=None
        skin.files.files={}
        skin.face.return_value=SimpleNamespace(width=45,height=12)
        surface=Mock()
        d.__dict__.update(view=v,popup=v.popup,actions={},resume=False,skin=skin,files=SimpleNamespace(mod_notice=''),
                          app=SimpleNamespace(profiles=['a','b']),profile='a',canvas=Mock(),image=1,field=Mock(),field_bg='black',edge='gold',
                          factor=.73,ox=-51,oy=19,background={},army='a',enemy='b',armies=['a'],enemies=['b'],
                          hover=None,notice='',commanders=2,fog=True,difficulty='hard',tier='standard',size='Normal',
                          difficulties={'hard':'Hard','easy':'Easy'},tiers={},lengths={},available_regions=['a','b'],
                          region='a',region_labels={},wide_factions=False,custom_regions=True,surface=lambda w,h:surface)
        with patch('campaign_dialog.ImageTk.PhotoImage'):
            d.draw()
        self.assertNotIn('fog',d.actions)
        self.assertIn('profileleft',d.actions)
        hard=d.actions['difficulty','hard']
        easy=d.actions['difficulty','easy']
        self.assertEqual(easy[0]-hard[0]-hard[2],19)
        self.assertEqual(easy[2:4],(80,42))
        self.assertEqual(d.actions['continue'][2:4],(210,48))
        r1,r2=d.actions['region','a'],d.actions['region','b']
        self.assertAlmostEqual(r2[0]-r1[0]-r1[2],13,delta=1)
        for key,(x,y,w,h,_) in d.actions.items():
            self.assertEqual(d.hit(SimpleNamespace(x=d.ox+d.u(x+w/2),y=d.oy+d.u(y+h/2))),key)
        x,y,w,h=surface.rect.call_args_list[1].args[:4]
        self.assertEqual(h,38)
        self.assertEqual(x,d.actions['continue'][0]+20+210)
        d.field.place.assert_called_once_with(x=d.ox+d.u(x+5),y=d.oy+d.u(y+3),
            width=d.u(x+w-5)-d.u(x+5),height=d.u(y+h-3)-d.u(y+3))
        text={call.args[2]:call.args for call in surface.text.call_args_list}
        self.assertEqual(text['NAME'][3:5],(14,'#0c2238'))
        self.assertEqual(text['Hard'][4],'#010203')
        d.choose=Mock()
        easy[-1]()
        d.choose.assert_called_once_with('difficulty','easy')

    def test_dynamic_nodes_are_replaced_without_mutating_mounted_xml(self):
        v=view()
        original=ElementTree.tostring(v.root)
        sizes={key:(80,30) for key in ('jc_2','jc_3','jc_4','region_a','region_b','il_campaign_name',
                                       'btn_create_campaign','btn_difficulty_hard','btn_difficulty_easy')}
        for regions in (['a','b'],['b']):
            boxes=creation_boxes(v,{'difficulty':('difficulty',['hard','easy'])},regions,False,sizes,None)
            self.assertEqual({key for key in boxes if isinstance(key,str) and key.startswith('region_')},
                             {'region_'+r for r in regions})
            self.assertNotIn('btn_difficulty_unused',boxes)
            self.assertNotIn('txt_profile',boxes)
        self.assertEqual(ElementTree.tostring(v.root),original)

    def test_missing_view_keeps_controls_usable(self):
        sizes={key:(100,32) for key in ('jc_2','jc_3','jc_4','region_a','il_campaign_name','cb_fog_of_war',
                                        'btn_create_campaign','btn_difficulty_easy','txt_selected_army',
                                        'txt_selected_enemy_army')}
        groups={'difficulty':('difficulty',['easy']),'tier':('resources',[]),'size':('duration',[])}
        boxes=creation_boxes(view(None),groups,['a'],False,sizes,None)
        for key in sizes:
            self.assertGreater(min(boxes[key][2:]),0)
        self.assertLess(boxes['jc_2'][1],boxes['btn_create_campaign'][1])

    def test_unknown_stack_falls_back_without_enabling_disabled_choices(self):
        v=view(b"""<Layout><Content><Unsupported><Children>
            <PictureStateButton id="btn_difficulty_easy" resource="easy"/>
            <PictureStateButton id="btn_difficulty_hard" resource="hard"/>
            <PictureStateButton id="btn_difficulty_normal" resource="normal" active="false"/>
            <TextButton id="btn_create_campaign"/>
            </Children></Unsupported></Content></Layout>""")
        choices=v.choices('difficulty',dict(easy='Easy',normal='Normal',hard='Hard'))
        self.assertEqual(list(choices),['easy','hard'])
        groups={'difficulty':('difficulty',choices)}
        sizes={key:(100,32) for key in ('jc_2','jc_3','jc_4','btn_create_campaign',
                                        'btn_difficulty_easy','btn_difficulty_hard')}
        boxes=creation_boxes(v,groups,[],False,sizes,None)
        self.assertNotIn('btn_difficulty_normal',boxes)
        x,y,w,h=boxes['btn_difficulty_easy']
        self.assertLess(x+w,boxes['btn_difficulty_hard'][0])
