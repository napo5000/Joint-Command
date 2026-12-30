from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from joint_orders import SCRIPT, mission_overlays, script


class JointMissions(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))/'common/game'
        self.layer=self.root/'mods/maps/resource'
        self.ai=self.root/'mods/ai/resource'
        self.mods='"ai:0" "maps:0"'
        for folder in (self.root/'resource',self.layer,self.ai):
            (folder/'map').mkdir(parents=True)
        self.base=b'{"player" {operation set} "enemyid$" "dcg_on$"}'
        with ZipFile(self.root/'resource/map/multi.pak','w') as pak:
            pak.writestr('multi/dcg_script.inc',self.base)
            pak.writestr('multi/dcg_vars.inc','vars')
        with ZipFile(self.layer/'map/maps.pak','w') as pak:
            for key in ('multi/a/camp/Raid.MI','multi/b/camp/raid.mi',
                        'multi/c/camp/campaign_capture_the_flag.mi'):
                pak.writestr(key,'(include "../dcg_script.inc")')
        for region in ('d','e'):
            path=self.ai/'map/multi'/region/'camp/raid.mi'
            path.parent.mkdir(parents=True)
            path.write_bytes(b'(include "../dcg_vars.inc")')

    def test_exact_allowlist_packed_and_loose(self):
        keys={'multi/a/camp/raid.mi','multi/d/camp/raid.mi'}
        self.assertEqual(mission_overlays(self.root,self.mods,mission_keys=keys),{
            'map/multi/a/dcg_script.inc':b'(include "../dcg_script.inc")\r\n',
            'map/multi/d/dcg_vars.inc':b'(include "../dcg_vars.inc")\r\n'})
        self.assertEqual(mission_overlays(self.root,self.mods,mission_keys=[]),{})
        self.assertEqual(set(mission_overlays(self.root,self.mods)),{'map/multi/c/dcg_script.inc'})

    def test_native_leaves_custom_ai_and_mounted_includes_alone(self):
        with ZipFile(self.ai/'override.pak','w') as pak:
            pak.writestr('map/multi/dcg_script.inc','(include "custom_ai.inc")')
            pak.writestr('map/multi/c/dcg_script.inc','(include "../custom_ai.inc")')
        self.assertEqual(mission_overlays(self.root,self.mods),{})
        with self.assertRaisesRegex(ValueError,'Unsupported Conquest'):
            script(self.root,self.mods)

    def test_deleted_missions_and_nested_pak_replacements(self):
        (self.ai.parent/'mod.info').write_text(
            '{delete "resource/map/multi/a/"}\n{delete "resource/map/multi/b/camp/raid.mi"}')
        with ZipFile(self.ai/'map/multi/ai.pak','w') as pak:
            pak.writestr('multi/a/camp/raid.mi',
                         '; (include "../dcg_script.inc")\n( include "../dcg_vars.inc")')
        keys={'multi/a/camp/raid.mi','multi/b/camp/raid.mi'}
        self.assertEqual(set(mission_overlays(self.root,self.mods,mission_keys=keys)),
                         {'map/multi/a/dcg_vars.inc'})

    def test_custom_pilot_fix_keeps_ai_and_skips_unselected_copy(self):
        (self.ai.parent/'mod.info').write_text('{delete "resource/set/breed/mp/old/"}')
        mission=(b'{Human "" 0x1} {Human "mp/old/pilot" 0x2}\r\n'
                 b'(include "../dcg_script.inc")\r\n(include "/map/ai/custom.inc")')
        with ZipFile(self.ai/'map/custom.pak','w') as pak:
            pak.writestr(r'multi\a\camp\raid.mi',mission)
            pak.writestr('multi/b/camp/raid.mi',mission)
        key='multi/a/camp/raid.mi'
        self.assertEqual(mission_overlays(self.root,self.mods,mission_keys={key}),{
            'map/'+key:mission.replace(b'mp/old/pilot',b''),
            'map/multi/a/dcg_script.inc':b'(include "../dcg_script.inc")\r\n'})

    def test_legacy_orders_follow_winning_script(self):
        with ZipFile(self.layer/'shared.pak','w') as pak:
            pak.writestr('map/multi/dcg_script.inc',self.base+b' lower')
        with ZipFile(self.ai/'map/ai.pak','w') as pak:
            pak.writestr('multi/dcg_script.inc',self.base+b' packed')
        suffix=b'\r\n(include "joint_command.inc")\r\n'
        self.assertEqual(script(self.root,self.mods),self.base+b' packed'+suffix)
        (self.ai/SCRIPT).write_bytes(self.base+b' loose')
        self.assertEqual(script(self.root,self.mods),self.base+b' loose'+suffix)
