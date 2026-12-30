import unittest
from unittest.mock import patch
import manager
import test_conquest
from detection import campaign_path, game_state


class DetectionTests(unittest.TestCase):
    def setUp(self):
        fixture = test_conquest.TestCommand()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.home = fixture.root
        self.log = self.home / 'log/game.log'
        self.log.parent.mkdir()
        self.folder = self.home / 'profiles/123/campaign'
        self.folder.mkdir(parents=True)
        self.first, self.second = [
            fixture.host.write(self.folder, name, fixture.host.info, fixture.host.army)
            for name in ('Conquest 1', 'Conquest 12')]
        self.event('Loading profile 123 from file goh.profile_v2.123.saves')

    def event(self, line):
        with self.log.open('a', encoding='utf8') as stream:
            stream.write('[00:01:45] ' + line + '\n')

    def test_profile_and_session(self):
        self.event('Creating Campaign: Conquest 1')
        self.event('SyncFile: include campaign/conquest 12.sav')
        self.assertEqual(campaign_path(self.home, 0), self.first)
        self.assertIsNone(campaign_path(self.home, None))
        self.assertIsNone(campaign_path(self.home, self.log.stat().st_mtime+5))
        self.event('GUI: Close active normal page page_dynamic_campaign')
        self.assertIsNone(campaign_path(self.home, 0))

    def test_only_new_matching_load_after_main_menu(self):
        self.event('Loading Campaign: Conquest 1')
        self.event('GUI: Activate page page_main')
        checkpoint=game_state(self.home,0)
        self.assertTrue(checkpoint.menu)
        self.event('GUI: Close active normal page page_main')
        self.assertFalse(game_state(self.home,0).menu)
        self.event('Creating Campaign: Conquest 1')
        self.assertFalse(game_state(self.home,0).loaded_after(checkpoint,self.first))
        self.event('Loading Campaign: conquest 1')
        self.assertTrue(game_state(self.home,0).loaded_after(checkpoint,self.first))
        self.assertFalse(game_state(self.home,0).loaded_after(checkpoint,self.second))
        self.event('Campaign file is corrupted!')
        self.assertFalse(game_state(self.home,0).loaded_after(checkpoint,self.first))
        self.event('Loading Campaign: Conquest 12')
        self.assertEqual(campaign_path(self.home, 0), self.second)
        self.event('Loading profile 456 from file goh.profile_v2.456')
        self.assertIsNone(campaign_path(self.home, 0))

    def test_no_fallback_or_companion_slots(self):
        for name in ('client test', 'joint battle'):
            (self.folder/(name+'.sav')).touch()
        for name in ('Client Test','Joint Battle','Missing','../campaign/conquest 1'):
            self.event('Loading Campaign: '+name)
            self.assertIsNone(campaign_path(self.home, 0))

    def test_first_save_appears_while_campaign_stays_open(self):
        from conquest import Army
        with patch.multiple(manager,HOME=self.home,OUT=self.home/'out'), patch.object(manager,'game_started',return_value=0):
            self.event('Creating Campaign: Test')
            app=manager.Manager()
            app.withdraw()
            self.addCleanup(app.shutdown)
            self.assertIsNone(app.local)
            self.assertIn('Test is open',app.detection_note)
            self.assertIsNone(campaign_path(self.home,0))
            source=manager.Save(self.first)
            target=source.write(self.folder,'Test',source.info,Army())
            app.detect_host(force=True)
            self.assertIn('stage I',app.detection_note)
            source.write(self.home,'Test',source.info,source.army).replace(target)
            app.detect_host(force=True)
            self.assertEqual(app.local.path,target)
            self.assertFalse(app.detection_note)

    def test_pin_at_invitation(self):
        with patch.multiple(manager,HOME=self.home,OUT=self.home/'out'), patch.object(manager,'game_started',return_value=0):
            app=manager.Manager()
            app.withdraw()
            self.addCleanup(app.shutdown)
            self.assertIsNone(app.local)
            self.event('Loading Campaign: Conquest 1')
            app.detect_host(force=True)
            self.assertEqual(app.local.path,self.first)
            def controls(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from controls(child)
            self.assertFalse(any(isinstance(w,manager.ttk.Combobox) or
                                 isinstance(w,manager.tk.Button) and w['text'].startswith('Internet')
                                 for w in controls(app)))
            self.event('Loading Campaign: Conquest 12')
            with patch.object(app.net,'internet',return_value='test') as invite, patch.object(app,'copy'):
                with self.assertRaises(ValueError):
                    app.host()
                invite.assert_not_called()
                self.assertEqual(app.local.path,self.second)
                app.host()
                invite.assert_called_once_with()
            self.event('Loading Campaign: Conquest 1')
            app.detect_host(force=True)
            self.assertEqual(app.local.path,self.second)
            app.leave()
            app.detect_host(force=True)
            self.assertEqual(app.local.path,self.first)
