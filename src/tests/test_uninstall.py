"""Settings install and removal against a disposable Steam library."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

import joint_orders
import native_runtime as runtime
from slots import fingerprint


class IntegrationTests(TestCase):
    def setUp(self):
        tmp=self.enterContext(TemporaryDirectory())
        base=Path(tmp)
        self.root=base/'steamapps/common/goh'
        self.out=base/'Joint Command'
        self.save=self.out/'Campaigns'/'test.sav'
        self.save.parent.mkdir(parents=True)
        self.save.write_bytes(b'personal campaign')
        self.dll=runtime.directory(self.root)/'dxgi.dll'
        self.dll.parent.mkdir(parents=True)
        self.game=self.dll.with_name('call_to_arms.exe')
        self.game.write_bytes(b'disposable game')
        package=base/'Runtime'
        package.mkdir()
        source=package/'JointCommandRuntime.dll'
        source.write_bytes(b'current runtime')
        self.mod=self.root/'mods/JointCommand'
        self.mission=self.mod/'resource'/joint_orders.SCRIPT
        self.pak=self.root/'resource/map/multi.pak'
        self.pak.parent.mkdir(parents=True)
        with ZipFile(self.pak,'w') as archive:
            archive.writestr('multi/dcg_script.inc',
                b'{"player" {operation set} {var "enemyid$"} {var "dcg_on$"}}')
        self.running=self.enterContext(patch.object(runtime,'running',return_value=False))
        self.enterContext(patch.multiple(runtime,PACKAGE=package,
            GAME_HASH=fingerprint(self.game),RUNTIME_HASH=fingerprint(source)))
        runtime.provision(self.root,self.out)
        self.assertTrue(runtime.available(self.root))
        self.assertTrue(self.mission.is_file())

    def test_uninstall_survives_restart_until_explicit_reinstall(self):
        for _ in range(2):
            runtime.uninstall(self.root,self.out)
            self.assertTrue(runtime.disabled(self.out))
            with patch.object(runtime,'ensure_installed') as ensure:
                self.assertEqual(runtime.provision(self.root,self.out),('',False))
                ensure.assert_not_called()
            self.assertFalse(self.dll.exists())
            self.assertFalse(self.mod.exists())
            self.assertEqual(self.save.read_bytes(),b'personal campaign')
        (self.out/'runtime-disabled').touch()
        runtime.reinstall(self.root,self.out)
        self.assertFalse(runtime.disabled(self.out))
        self.assertFalse((self.out/'runtime-disabled').exists())
        self.assertTrue(runtime.available(self.root))
        self.assertTrue(self.mission.is_file())

    def test_game_open_prevents_changes(self):
        self.running.return_value=True
        for action in (runtime.uninstall,runtime.reinstall):
            with self.assertRaisesRegex(ValueError,'Close GOH'):
                action(self.root,self.out)
            self.assertFalse(runtime.disabled(self.out))
            self.assertTrue(runtime.available(self.root))
            self.assertTrue(self.mission.is_file())

    def test_unknown_dll_and_custom_files_are_kept(self):
        self.dll.write_bytes(b'other graphics add-on')
        self.mission.write_bytes(b'custom mission')
        status=runtime.uninstall(self.root,self.out)
        self.assertIn('Kept',status)
        self.assertEqual(self.dll.read_bytes(),b'other graphics add-on')
        self.assertEqual(self.mission.read_bytes(),b'custom mission')
        with self.assertRaisesRegex(ValueError,'Another'):
            runtime.reinstall(self.root,self.out)
        self.assertTrue(runtime.disabled(self.out))

    def test_blocked_runtime_removal_can_be_retried(self):
        with patch.object(runtime,'configure',side_effect=PermissionError('DLL busy')):
            with self.assertRaisesRegex(PermissionError,'DLL busy'):
                runtime.uninstall(self.root,self.out)
        self.assertFalse(runtime.disabled(self.out))
        self.assertTrue(runtime.available(self.root))
        self.assertTrue(self.mission.is_file())
        runtime.uninstall(self.root,self.out)
        self.assertTrue(runtime.disabled(self.out))

    def test_extra_content_and_workshop_survive(self):
        personal=self.mod/'private.txt'
        personal.write_text('keep')
        workshop=self.root.parents[1]/'workshop/content/400750/12345'
        runtime.uninstall(self.root,self.out)
        self.assertTrue(self.mission.is_file())
        self.assertEqual(personal.read_text(),'keep')
        personal.unlink()
        workshop.parent.mkdir(parents=True)
        self.mod.rename(workshop)
        runtime.uninstall(self.root,self.out)
        self.assertTrue((workshop/'resource'/joint_orders.SCRIPT).is_file())
        runtime.reinstall(self.root,self.out)
        self.assertFalse(self.mod.exists())

    def test_older_packaged_runtime_and_companion(self):
        self.dll.write_bytes(b'previous build')
        info=self.mod/'mod.info'
        info.write_bytes(joint_orders.INFO.replace(b'Joint Command -',b'Joint Command Online -'))
        with patch.object(runtime,'RELEASE_010',fingerprint(self.dll)):
            runtime.uninstall(self.root,self.out)
        self.assertFalse(self.mod.exists())
        self.assertFalse(self.dll.exists())

    def test_missing_or_changed_game_files_preserve_unverifiable_mod(self):
        self.pak.unlink()
        runtime.uninstall(self.root,self.out)
        self.assertTrue(self.mission.is_file())
        self.assertFalse(self.dll.exists())
        self.game.write_bytes(b'updated game')
        with self.assertRaisesRegex(ValueError,'unsupported'):
            runtime.reinstall(self.root,self.out)
        self.assertTrue(runtime.disabled(self.out))

    def test_linked_content_is_never_removed(self):
        linked=self.mod/'resource/map'
        with patch.object(runtime,'_linked',side_effect=lambda path:path in (linked,self.dll)):
            runtime.uninstall(self.root,self.out)
        self.assertTrue(self.mission.is_file())
        self.assertTrue(self.dll.is_file())
