from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import manager
import settings


class SettingsTests(TestCase):
    def setUp(self):
        self.out=Path(self.enterContext(TemporaryDirectory()))

    def test_options_persist_independently(self):
        read=lambda:settings.Automation.read(self.out)
        self.assertEqual(read(),settings.Automation(True,True))
        read().change(self.out,'auto_load',False)
        self.assertEqual(read(),settings.Automation(False,True))
        read().change(self.out,'auto_map',False)
        self.assertEqual(read(),settings.Automation(False,False))
        read().change(self.out,'auto_load',True)
        self.assertEqual(read(),settings.Automation(True,False))
        read().change(self.out,'auto_invite',False)
        self.assertEqual(read(),settings.Automation(True,False,False))
        read().change(self.out,'auto_map',True)
        self.assertEqual(read(),settings.Automation(True,True,False))
        read().change(self.out,'auto_invite',True)
        self.assertEqual(read(),settings.Automation())

    def test_invite_preference_upgrade_and_corruption(self):
        path=self.out/'settings.json'
        path.write_text('{"auto_load":false,"auto_map":true}')
        self.assertEqual(settings.Automation.read(self.out),settings.Automation(False,True,True))
        for value in ('{"auto_map":"on","auto_load":1}', 'incomplete', '[]', '{}',
                      '{"auto_load":false,"auto_map":false,"auto_invite":"true"}'):
            with self.subTest(value=value):
                path.write_text(value)
                self.assertEqual(settings.Automation.read(self.out),settings.Automation(False,False,False))

    def test_confirmation_and_lobby_guard(self):
        app=SimpleNamespace(net=SimpleNamespace(connected=False),invite='',waiting=None,
                            connecting=False,round_id=None,preparing=None,planner=None,
                            sandbox=False,render=Mock(),native_enabled=True)
        with patch.object(settings.native_runtime,'uninstall',return_value='Removed') as remove, \
                patch.object(settings.messagebox,'askyesno',return_value=False) as confirm:
            settings.change_installation(app,self.out,self.out,False)
            remove.assert_not_called()
            confirm.return_value=True
            app.net.connected=True
            with self.assertRaises(ValueError):
                settings.change_installation(app,self.out,self.out,False)
            app.net.connected=False
            app.sandbox=True
            with self.assertRaises(ValueError):
                settings.change_installation(app,self.out,self.out,False)
            remove.assert_not_called()
            app.sandbox=False
            settings.change_installation(app,self.out,self.out,False)
            remove.assert_called_once_with(self.out,self.out)
            self.assertFalse(app.native_enabled)
            app.render.assert_called_once()

    def test_manager_applies_manual_options_to_next_launch(self):
        app=Mock(native_enabled=True,party_size=2,round_id='round',sandbox=False,
                 automation=settings.Automation(False,False,False),reload_pending=(self.out/'state',None,None))
        app.transfer.active=None
        app.net.connected=True
        (self.out/'state').write_text('{}')
        with patch.object(manager,'launch_game') as start, patch.object(manager,'Save'), \
                patch.object(manager,'verify_prepared',return_value=True), \
                patch.object(manager.native_bridge,'Launch') as request:
            request.return_value.auto_load=False
            manager.Manager.begin_launch(app,'Test')
            start.assert_called_once()
            self.assertEqual(request.call_args.kwargs,dict(auto_load=False,auto_map=False,auto_invite=False))
            self.assertIs(app.transfer.active,request.return_value)

    def test_setup_retry_after_uninstall_has_no_effect(self):
        (self.out/'integration-disabled').touch()
        with patch.object(manager,'OUT',self.out), patch.object(manager.native_runtime,'provision') as provision:
            manager.Manager.finish_setup(Mock())
            provision.assert_not_called()
