from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from catalog import Resources, BASE, DC
from mod_stack import entries, matches, save_stack
from operation import active_mods,check_mods,ModMismatch


class ModStackTests(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory()))
        self.game=self.home/'common/Game'
        self.profile=self.home/'profiles/1'
        self.profile.mkdir(parents=True)
        self.main=self.home/'workshop/content/400750/77/resource'
        self.patch=self.game/'mods/Balance Patch/resource'
        self.main.mkdir(parents=True)
        self.patch.mkdir(parents=True)
        self.mods=save_stack('"mod_77:1234" "Balance Patch:0"')

    def files(self):
        files=Resources(self.game,self.mods)
        self.addCleanup(files.close)
        return files

    def test_save_priority_beats_order_and_whitespace(self):
        self.assertEqual(entries(self.mods),['Balance Patch','mod_77'])
        self.assertTrue(matches(self.mods,'"balance patch:0" "MOD_77:0"'))
        self.assertFalse(matches(self.mods,'"mod_77:0" "Balance Patch:0"'))
        (self.profile/'options.set').write_text('{options {mods "mod_77:888" "Balance Patch:0"}}')
        check_mods(self.home,'1',self.mods)
        with self.assertRaisesRegex(ValueError,'Current order'):
            check_mods(self.home,'1','"mod_77:0" "Balance Patch:0"')

    def log(self,text):
        path=self.home/'log/game.log'
        path.parent.mkdir(exist_ok=True)
        path.write_text('[00:00:01] Loading profile 1 from file options.set\n'+text)
        return path.stat().st_mtime

    def test_live_completed_mod_application_beats_saved_preferences(self):
        (self.profile/'options.set').write_text('{mods "old:0"}')
        end=self.log('[00:00:02] Mod: applying mods\n'
                     '[00:00:02] Mod: activate mod old\n'
                     '[00:00:03] STARTUP stage=multiplayer_resources mod_frame=1\n'
                     '[00:01:00] Mod: applying new mods\n'
                     '[00:01:01] Mod: disable mod JointCommand\n'
                     '[00:01:01] Mod: activate mod mod_77\n'
                     '[00:01:02] Mod: activate mod Balance Patch\n'
                     '[00:01:03] STARTUP stage=multiplayer_resources mod_frame=2\n')
        with patch('operation._running_since',return_value=end-10):
            self.assertEqual(entries(active_mods(self.home,'1')),['mod_77','Balance Patch'])
            check_mods(self.home,'1',self.mods)
        # A completed vanilla mount is distinct from an unknown mount.
        end=self.log('Mod: applying mods\nSTARTUP stage=multiplayer_resources mod_frame=0\n')
        with patch('operation._running_since',return_value=end-10):
            self.assertIsNone(active_mods(self.home,'1'))
            check_mods(self.home,'1',None)

    def test_stale_incomplete_or_other_profile_log_uses_saved_order(self):
        saved='"mod_77:0" "Balance Patch:0"'
        (self.profile/'options.set').write_text('{mods '+saved+'}')
        mount='Mod: applying mods\nMod: activate mod old\n'
        completed=mount+'STARTUP stage=multiplayer_resources mod_frame=1\n'
        for reason,log,offset in (
            ('stale',completed,10),('closed',completed,None),('incomplete',mount,-10),
            ('truncated',completed.rstrip(),-10),
            ('applying again',completed+'Mod: applying new mods\nMod: activate mod extra\n',-10),
            ('other profile',completed+'Loading profile 2 from file options.set\n'+completed,-10)):
            end=self.log(log)
            with self.subTest(reason=reason),patch('operation._running_since',return_value=(
                    None if offset is None else end+offset)):
                self.assertEqual(active_mods(self.home,'1'),saved)

    def test_mod_warnings_distinguish_order_from_extra_companion(self):
        (self.main.parent/'mod.info').write_text('{mod {name "Core pack"}}')
        options=self.profile/'options.set'
        options.write_text('{mods "Balance Patch:0" "mod_77:42"}')
        with self.assertRaises(ModMismatch) as error:
            check_mods(self.home,'1',self.mods,self.game)
        self.assertIn('Core pack → Balance Patch',str(error.exception))
        self.assertIn('Current order: Balance Patch → Core pack',str(error.exception))
        options.write_text('{mods "mod_77:42" "Balance Patch:0" "jointcommand:0"}')
        with self.assertRaisesRegex(ModMismatch,'disable only JointCommand.*Apply') as error:
            check_mods(self.home,'1',self.mods,self.game)
        self.assertIn('Keep the Joint Command app open',str(error.exception))
        options.write_text('{mods "Balance Patch:0" "mod_77:42" "JointCommand:0"}')
        with self.assertRaisesRegex(ModMismatch,'Current order'):
            check_mods(self.home,'1',self.mods,self.game)

    def test_required_layers_must_be_active_in_the_declared_order(self):
        (self.main.parent/'mod.info').write_text('{name "Original"}')
        (self.patch.parent/'mod.info').write_text(
            '{name "Patch"} ; {require "ignored"}\n{require "mod_77"} {require "original"}')
        self.assertEqual(self.files().layers[1:],[self.main,self.patch])
        for active in ('"Balance Patch"', '"Balance Patch" "mod_77"'):
            with self.assertRaisesRegex(ValueError,'Enable mod_77 before Patch'):
                Resources(self.game,save_stack(active),menu='create')

    def test_nested_packs_includes_and_loose_overrides(self):
        with ZipFile(self.main/'general.pak','w') as archive:
            archive.writestr(DC+'unit_research_test.set',r'(include "grid\part.inc")')
            archive.writestr(DC+'grid/part.inc','(include "../bonus.inc")')
            archive.writestr(DC+'bonus.inc','original')
            archive.writestr('interface/text/desc/army.pot',
                             'msgctxt "desc/squad/scout"\nmsgid "Recon"')
        (self.patch/'set').mkdir()
        with ZipFile(self.patch/'set/patch.pak','w') as archive:
            archive.writestr('dynamic_campaign/bonus.inc','packed')
            archive.writestr('balance/prices.inc','{cost 51}')
        target=self.patch/DC/'bonus.inc'
        target.parent.mkdir()
        target.write_text('"A;B" (include "../balance/prices.inc") ; ignored')
        files=self.files()
        self.assertEqual(files.text(DC+'unit_research_test.set').strip(),'"A;B" {cost 51}')
        self.assertEqual(files.names()['scout'],'Recon')
        self.assertEqual(files.layers[1:],[self.main,self.patch])

    def test_different_script_with_same_mod_id_changes_rules_fingerprint(self):
        script=self.patch/'script/multiplayer/modes/conquest.lua'
        script.parent.mkdir(parents=True)
        script.write_text('first')
        before=self.files().gameplay_id
        self.assertEqual(before,self.files().gameplay_id)
        script.write_text('second')
        self.assertNotEqual(before,self.files().gameplay_id)

    def test_delete_masks_lower_layers_before_current_replacements(self):
        with ZipFile(self.main/'rules.pak','w') as pak:
            pak.writestr(BASE+'units_red.set','old')
            pak.writestr(BASE+'units_blue.set','removed')
            pak.writestr(DC+'old.set','removed')
            pak.writestr(DC+'keep.set','kept')
        (self.patch.parent/'mod.info').write_text(
            '{mod {delete "resource/'+BASE+'"} {delete "resource/'+DC+'old.set"}\n'
            '; {delete "resource/'+DC+'keep.set"}\n}')
        override=self.patch/BASE/'units_red.set'
        override.parent.mkdir(parents=True)
        override.write_text('new')
        files=self.files()
        self.assertNotIn(BASE+'units_blue.set',files.files)
        self.assertNotIn(DC+'old.set',files.files)
        self.assertEqual(files.text(DC+'keep.set'),'kept')
        self.assertEqual(files.text(BASE+'units_red.set'),'new')

    def test_nested_packs_share_paths_with_loose_overrides(self):
        folder=self.patch/'interface/pages/multi'
        folder.mkdir(parents=True)
        with ZipFile(folder/'flags.pak','w') as archive:
            archive.writestr('flag_custom.dds',b'packed')
        key='pages/multi/flag_custom.dds'
        self.assertEqual(self.files().read(key),b'packed')
        (folder/'flag_custom.dds').write_bytes(b'loose')
        self.assertEqual(self.files().read(key),b'loose')
        inventory=self.patch/'set/stuff/rifle/test'
        inventory.parent.mkdir(parents=True)
        inventory.write_text('first')
        before=self.files().gameplay_id
        inventory.write_text('second')
        self.assertNotEqual(before,self.files().gameplay_id)

    def test_missing_or_invalid_input_never_silently_loads_vanilla(self):
        for raw in ['"../escape:0"','"bad:abc"','"mod_78:0"','"mod_77:0" garbage','".."','"C:\\bad"']:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                Resources(self.game,raw)

    def test_patch_diagnostics_follow_actual_templates_and_overrides(self):
        (self.main.parent/'mod.info').write_text('{mod\n{name "Custom rules"}\n}')
        units=BASE+'units_blue.set'
        with ZipFile(self.main/'game.pak','w') as archive:
            archive.writestr(BASE+'settings_extra.set','(define "convoy" {content "*"})')
            archive.writestr(units,'{"jeep" ("convoy" side(blue) cp(7))}')
        patch=self.patch/units
        patch.parent.mkdir(parents=True)
        patch.write_text('{"jeep" ("convoy" side(blue) cp(19))}')
        files=self.files()
        self.assertFalse(files.mod_notice)
        self.assertIn('cp(19)',files.text(units))
        self.mods=save_stack('"Balance Patch" "mod_77"')
        files=self.files()
        self.assertIn('overridden by Custom rules',files.mod_notice)
        self.assertIn('cp(7)',files.text(units))
        self.mods=save_stack('"Balance Patch"')
        self.assertIn('missing unit template convoy',self.files().mod_notice)
