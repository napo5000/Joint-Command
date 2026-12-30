from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch

from PIL import Image

from campaign_dialog import CampaignDialog
from campaign_labels import faction_choices,faction_names,flag_paths,mounted_flag
from catalog import DC
from operation import installed_side,lobby_sides,settings


class ConversionFactions(TestCase):
    def setUp(self):
        data={
            DC+'values.set':'{Regions {coast {AvailableMatchups "ger rus"}}}',
            DC+'map_points.set':'''{Regions {coast {Maps {"multi/a:campaign_capture_the_flag"}}}
                {inland {Maps {"multi/b:campaign_capture_the_flag"}}}} {Duration {Normal {Enablecount 1}}}''',
            'text/alliances.pot':'msgctxt "mp/alliance/league"\nmsgid "<b>League</b>"',
            'text/armies.pot':'msgctxt "mp/army/red"\nmsgid "Guard"\nmsgctxt "mp/army/blue"\nmsgid "Guard"',
            'set/multiplayer/armies/red.set':'{army {icon "/interface/pages/multi/flag_shared"}}',
        }
        self.files=SimpleNamespace(files={key:(1,) for key in data},text=data.__getitem__,
            read=lambda key:data[key].encode(),mods='"Conversion:0"',
            layers=[None,Path(self.enterContext(TemporaryDirectory()))/'resource'],
            conversion_players={'red','blue','green'},conversion_enemies={'league','blue'},
            conversion_matchups={'coast':[('red','league'),('blue','league'),('red','league'),
                                          ('league','blue'),('green','blue'),('blue','blue'),('red','green')],
                                 'inland':[('green','league')]})

    def test_conversion_roles_and_lobby(self):
        f=self.files
        regions=settings(f)[0]
        self.assertEqual(regions['coast'],[('red','league'),('blue','league'),('green','blue')])
        self.assertEqual(lobby_sides(f,regions,dict(region='coast',enemyArmy='league')),{'red','blue','green'})
        self.assertTrue(installed_side(f,'league',enemy=True))
        self.assertFalse(installed_side(f,'league'))
        f.conversion_matchups={}
        with self.assertRaisesRegex(ValueError,'No playable'):
            settings(f)

    def test_dialog_uses_coalition_and_distinguishes_duplicate_names(self):
        from operation import Mission
        eligible=[Mission('multi/a:campaign_capture_the_flag','','','4x4',1)]
        self.enterContext(patch('campaign_dialog.missions',return_value=eligible))
        dialog=CampaignDialog.__new__(CampaignDialog)
        dialog.army,dialog.enemy,dialog.region,dialog.size='ger','rus','coast','Normal'
        dialog.configure_rules(self.files)
        self.assertEqual(dialog.enemies,['league'])
        self.assertEqual(dialog.sides['league'],'LEAGUE')
        self.assertEqual(dialog.sides['red'],'GUARD (RED)')
        self.assertEqual(dialog.sides['blue'],'GUARD (BLUE)')
        dialog.army='green'
        dialog.align('army')
        self.assertEqual(dialog.enemy,'blue')
        self.assertNotIn('league',dialog.armies)

    def test_large_lobby_keeps_every_choice_and_announces_the_selected_code(self):
        import tkinter as tk
        from tkinter import ttk
        from conquest_menu import faction_row
        try:
            root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        self.addCleanup(root.destroy)
        codes=['red','blue']+['side_'+str(i) for i in range(72)]
        choices=faction_choices(codes,faction_names(self.files))
        app=SimpleNamespace(factions={label:side for side,label in choices.items()},
            faction=tk.StringVar(root,value=choices['red']),u=int,frame=lambda parent,**kw:tk.Frame(parent),
            label=Mock(),button=Mock(),build_army=Mock(),net=Mock())
        def combo(parent,var,values,width):
            app.box=ttk.Combobox(parent,textvariable=var,values=values,width=width,state='readonly')
            return app.box
        app.combo=combo
        with patch('peer_card.update_flag') as update:
            faction_row(app,root)
            self.assertEqual(len(app.box['values']),74)
            self.assertFalse(app.net.announce_faction.called)
            app.box.current(73)
            app.box.event_generate('<<ComboboxSelected>>')
            root.update()
            self.assertEqual(app.factions[app.faction.get()],codes[-1])
            app.net.announce_faction.assert_called_once_with(codes[-1])
            update.assert_called_once_with(app,0,codes[-1])

    def test_declared_icon_and_later_override(self):
        f=self.files
        alias='pages/multi/flag_shared.tga'
        f.files[alias]=(1,)
        self.assertEqual(flag_paths(f,'red')[0],alias)
        override='pages/multi/flag_red.png'
        f.files[override]=(2,)
        skin=SimpleNamespace(files=f,asset=Mock(return_value=Image.new('RGBA',(40,20),'red')))
        self.assertEqual(mounted_flag(skin,'red').size,(40,20))
        skin.asset.assert_called_once_with(override)
