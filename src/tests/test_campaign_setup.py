from decimal import Decimal
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import manager as m
from campaign_setup import create
from client import initial_grant
from conquest import Save,RESOURCES
from detection import GameState


class CampaignTests(TestCase):
    def setUp(self):
        home=Path(self.enterContext(TemporaryDirectory()))
        self.folder=home/'profiles/123/campaign'
        self.folder.mkdir(parents=True)
        (home/'log').mkdir()
        (home/'log/game.log').write_text('[00:00:04] Product: CALL TO ARMS - GATES OF HELL - v1.069.0 - standard x64\n')
        self.enterContext(patch.multiple(m,HOME=home,OUT=home/'out'))
        self.enterContext(patch.object(m,'game_started',return_value=None))
        self.enterContext(patch('operation._running_since',return_value=None))
        self.enterContext(patch.object(m,'game_windows',return_value=[]))
        self.enterContext(patch.object(m,'persona',return_value='Ally'))
        self.enterContext(patch.object(m.Planner,'state'))
        self.enterContext(patch.object(m.Planner,'focus_force'))
        self.files=m.Resources(m.game_root(),None)
        self.addCleanup(self.files.close)

    def create(self,name='First Light'):
        return create(m.HOME,m.OUT,self.files,'123',name,'ger','rus','standard','normal')

    def test_menu_only_resources(self):
        from operation import settings
        browser=m.Resources(m.game_root(),None,menu='load')
        self.addCleanup(browser.close)
        self.assertIn('layout/views/menupopupdialogview.xml',browser.files)
        self.assertTrue(all(k.startswith('layout/') for k in browser.files))
        self.assertEqual({p.name for p in browser.archives},{'interface.pak'})
        setup=m.Resources(m.game_root(),None,menu='create')
        self.addCleanup(setup.close)
        self.assertEqual(settings(setup),settings(self.files))
        self.assertFalse(any(path.name=='scene.pak' for path in setup.archives))
        self.assertEqual(set(setup.files)-set(self.files.files),set())
        for files in (browser,setup,self.files):
            self.assertIn('layout/views/dynamiccampaigncreate.xml',files.files)
            self.assertIn('layout/views/dynamiccampaignoverview.xml',files.files)

    def app(self):
        app=m.Manager()
        app.withdraw()
        self.addCleanup(app.shutdown)
        return app

    def test_join_paste_shortcut_is_silent(self):
        app=self.app()
        app.switch('guest')
        app.update_idletasks()
        def descendants(root):
            for c in root.winfo_children():
                yield c
                yield from descendants(c)
        entry=next(c for c in descendants(app) if isinstance(c,m.tk.Entry))
        button=next(c for c in descendants(app) if isinstance(c,m.tk.Button) and c['text']=='Paste')
        controls={c['text']:c for c in descendants(app) if isinstance(c,m.tk.Button)}
        toolbar=controls['Join'].master.master
        self.assertTrue(all(controls[k].master.master is toolbar for k in ('Host','Paste','Connect')))
        self.assertIsNot(entry.master,toolbar)
        with patch.object(app,'clipboard_get',return_value='  JCtest123  ') as clipboard, \
             patch.object(entry,'bell') as bell,patch('goh_ui.ui_sound') as sound:
            entry.event_generate('<<Paste>>')
            self.assertEqual(app.code.get(),'JCtest123')
            clipboard.side_effect=m.tk.TclError('Empty clipboard')
            entry.event_generate('<<Paste>>')
            sound.assert_not_called()
            bell.assert_not_called()
            clipboard.side_effect=None
            button.invoke()
            sound.assert_called_once_with(app.art_root/'resource')

    def test_create_and_continue_buttons(self):
        app=self.app()
        def click(root,title):
            def children(w):
                for c in w.winfo_children():
                    yield c
                    yield from children(c)
            next(c for c in children(root) if isinstance(c,m.tk.Button) and c['text']==title).invoke()
            self.assertFalse(app.error)
        internet=self.enterContext(patch.object(m.Session,'internet',side_effect=['first','second']))
        clear=self.enterContext(patch.object(app,'clipboard_clear'))
        append=self.enterContext(patch.object(app,'clipboard_append'))
        click(app,'New campaign')
        deadline=time.monotonic()+5
        while not app.campaign_page and not app.error and time.monotonic()<deadline:
            app.update()
            time.sleep(.005)
        self.assertIsNotNone(app.campaign_page,app.error)
        dialog=app.campaign_page
        self.assertIs(dialog.winfo_toplevel(),app)
        self.assertIsNone(dialog.files.mods)
        self.assertEqual(len(dialog.sizes),4)
        self.assertNotIn('mission',dialog.actions)
        self.assertNotIn(('size','Unlimited'),dialog.actions)
        self.assertNotIn('preset',dialog.actions)
        dialog.actions['region','west'][-1]()
        self.assertEqual(dialog.enemies,['usa'])
        dialog.actions['size','Short'][-1]()
        dialog.actions['fog'][-1]()
        dialog.actions['continue'][-1]()
        self.assertEqual(app.local.info['region'],'west')
        self.assertEqual(app.local.info['duration'],'0')
        self.assertEqual(app.local.info['fogofwar'],'fog_off')
        self.assertTrue(app.local.path.exists())
        source=app.local.path
        self.assertEqual(app.status(),'Waiting for ally')
        clear.assert_not_called()
        append.assert_not_called()
        self.assertNotIn('Invitation copied',app.note)
        canvas,notice=app.canvas,app.invite_notice
        click(app,'Copy code')
        click(app,'Copy code')
        self.assertIs(app.canvas,canvas)
        self.assertIs(app.invite_notice,notice)
        self.assertEqual(notice['text'],app.note)
        self.assertEqual(append.call_count,2)
        append.assert_called_with('first')
        self.assertIn('Invitation copied',app.note)
        app.leave()
        click(app,'Continue')
        dialog=app.campaign_page
        self.assertIs(dialog.winfo_toplevel(),app)
        dialog.actions['continue'][-1]()
        self.assertEqual(app.local.path,source)
        self.assertEqual(app.invite,'second')
        self.assertEqual(internet.call_count,2)
        self.assertEqual(append.call_count,2)
        self.assertNotIn('Invitation copied',app.note)

    def test_creation_is_private_and_no_clobber(self):
        for name in ('../Bad','Client fake','CON','Joint game',''):
            with self.assertRaises(ValueError):
                self.create(name)
        slot=self.folder/'mine.sav'
        slot.write_bytes(b'untouched')
        with self.assertRaises(ValueError):
            self.create('Mine')
        save=self.create()
        with self.assertRaises(ValueError):
            self.create('FIRST LIGHT')
        self.assertEqual(slot.read_bytes(),b'untouched')
        self.assertFalse((self.folder/save.path.name).exists())
        self.assertEqual(save.info['mapPoints'].count('{name '),11)
        self.assertEqual(save.info['gameVersion'],'"1.069.0"')
        self.assertFalse(save.army.rows)

    def test_template_preserves_mod_rules_and_map(self):
        original=self.create()
        original.info.update(mods='"mod_123:0"',region='custom',mapPoints='{name custom}')
        original.files['point_1_1']=b'custom map'
        new=create(m.HOME,m.OUT,self.files,'123','Custom','ger','rus','standard','normal',original)
        for k in ('mods','region','mapPoints','mp','rp'):
            self.assertEqual(new.info[k],original.info[k])
        self.assertNotEqual(new.info['seed'],original.info['seed'])
        self.assertEqual(new.files,original.files)
        self.assertEqual(Save(original.path).info['region'],'ostfront')

    def test_guest_ready_first_with_game_closed(self):
        host,guest=self.app(),self.app()
        blank=self.create()
        with patch.object(host.net,'internet',side_effect=lambda:host.net.host('127.0.0.1')):
            host.select_campaign(blank)
        self.assertIsNone(host.planner)
        guest.switch('guest')
        guest.code.set(host.invite)
        guest.connect()
        def receive(app):
            packet=app.net.events.get(timeout=6)
            app.event(packet)
            return packet['kind']
        self.assertEqual(receive(host),'connected')
        self.assertEqual(receive(guest),'connected')
        self.assertEqual(receive(guest),'army')
        self.assertFalse(guest.other.army.rows)
        guest.faction.set('Britain')
        guest.build_army()
        self.assertEqual(receive(host),'editing')
        guest.planner.model.recruit('squad_rear_echelon_early_con(eng)',1)
        guest_canvas=guest.canvas
        guest.finish_planning(guest.planner,True)
        self.assertIs(guest.canvas,guest_canvas)
        self.assertEqual(receive(host),'army')
        self.assertEqual(receive(guest),'synced')
        host.auto_prepare(1)
        self.assertIsNone(host.preparing)
        self.assertIsNone(host.planner)
        host.open_host_planner()
        model=host.planner.model
        self.assertEqual([Decimal(model.info[k]) for k in RESOURCES],[450,500,3,2])
        model.recruit('squad_sicherung_con(ger)',1)
        host_canvas=host.canvas
        host.finish_planning(host.planner,True)
        self.assertIs(host.canvas,host_canvas)
        host.auto_prepare(2)
        self.assertEqual(receive(guest),'prepare')
        target=self.folder/blank.path.name
        self.assertFalse(target.exists())
        self.assertEqual(receive(host),'accepted')
        merged=Save(target)
        self.assertEqual([u for u,s,_ in merged.army.rows if s==1],
                         ['squad_sicherung_con(ger)','squad_rear_echelon_early_con(eng)'])
        self.assertEqual(Decimal(merged.info['mp']),376+Decimal(guest.local.info['mp']))
        self.assertFalse(Save(blank.path).army.rows)
        self.assertIsNone(guest.round_id)
        session=(10,11,'123')
        host.read_game=lambda:GameState(True,None,40,-1,session)
        host.check_reload()
        host.read_game=lambda:GameState(False,('First Light',target),110,68,session)
        host.check_reload()
        self.assertEqual(receive(guest),'ready')
        self.assertEqual(host.round_id,guest.round_id)
        resumed=self.app()
        self.enterContext(patch.object(resumed.net,'internet',return_value='resumed'))
        resumed.select_campaign(blank)
        self.assertEqual(resumed.round_id,host.round_id)
        result=merged.write(m.OUT,'First Light',dict(merged.info,playedGames='1'),merged.army)
        result.replace(target)
        host.returned=m.pending(self.folder)
        host.recover()
        self.assertEqual(receive(guest),'result')
        self.assertEqual(receive(host),'received')
        resumed.select_campaign(blank)
        self.assertEqual(resumed.local.info['playedGames'],'1')
        self.assertIsNone(initial_grant(resumed.local,m.OUT))

    def test_enabled_layers_only(self):
        from operation import active_mods
        log=m.HOME/'log/game.log'
        log.write_text('Loading profile 123 from file test\nMod: applying mods\n'
                       'Mod: disable mod MACE\nMod: applying new mods\n'
                       'Mod: activate mod mod_123\nMod: activate mod Local Pack\n')
        self.assertEqual(active_mods(m.HOME,'123'),'"mod_123:0" "Local Pack:0"')
        self.assertIsNone(active_mods(m.HOME,'321'))
        with log.open('a') as stream:
            stream.write('Mod: applying mods\nMod: disable mod mod_123\nMod: applying new mods\n')
        self.assertIsNone(active_mods(m.HOME,'123'))
        (self.folder.parent/'options.set').write_text('{options {mods "mod_456:0"}}')
        self.assertEqual(active_mods(m.HOME,'123'),'"mod_456:0"')

    def test_preview_and_back_do_not_start_a_lobby(self):
        app=self.app()
        for n in range(20):
            self.create('Test '+str(n))
        with patch.object(app.net,'internet') as start:
            app.campaign_dialog(True)
            page=app.campaign_page
            page.move_selection(19)
            self.assertEqual(page.slot,19)
            self.assertGreater(page.first,0)
            self.assertEqual(dict(page.info_rows)['Campaign'].lower(),page.saves[19].stem)
            page.actions['close'][-1]()
            start.assert_not_called()
            self.assertIsNone(app.campaign_page)

    def test_host_join_switch_has_no_slide(self):
        app=self.app()
        for role in ('guest','host','guest'):
            app.switch(role)
            self.assertFalse(app.canvas.bind('<Map>'))
        app.connecting=True
        app.render()
        self.assertTrue(app.canvas.bind('<Map>'))

    def test_idle_screens_omit_connection_panel(self):
        app=self.app()
        def labels(widget):
            for child in widget.winfo_children():
                if isinstance(child,m.tk.Label):
                    yield child['text']
                yield from labels(child)
        for role in ('host','guest'):
            app.switch(role)
            self.assertTrue({'Connection','Not connected'}.isdisjoint(labels(app.canvas)))
        app.connecting=True
        app.render()
        self.assertIn('Connection',labels(app.canvas))
