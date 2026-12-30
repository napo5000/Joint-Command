from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile
from zlib import crc32

from PIL import Image

from catalog import Resources
from goh_ui import Surface
from planner import Planner
from unit_art import breed_portrait


class ConversionCards(TestCase):
    def test_portrait_from_header_argument_or_direct_override(self):
        header='("header" skin(model) port(Officer))'
        self.assertEqual(breed_portrait(header),'officer')
        self.assertEqual(breed_portrait(header+' {portrait "Scout"}'),'scout')
        self.assertIsNone(breed_portrait('{breed {skin man}}'))

    def setUp(self):
        self.game=Path(self.enterContext(TemporaryDirectory()))/'game'
        self.mod=self.game/'mods'/'Example'
        self.scene=self.mod/'resource/interface/scene'
        self.scene.mkdir(parents=True)

    def resources(self):
        files=Resources(self.game,'"Example:0"')
        self.addCleanup(files.close)
        return files

    def test_default_pack_and_nested_loose_descriptions(self):
        loc=self.mod/'localizations'
        text=loc/'default/interface/text/entities'
        text.mkdir(parents=True)
        with ZipFile(loc/'default.pak','w') as z:
            z.writestr('interface/text/squads/part.pot',
                       'msgctxt "desc/squad/Guard(red)"\nmsgid "<b>Guard</b>"\n'
                       'msgctxt "desc/weapon/Rifle"\nmsgid "Old rifle"')
        (text/'gear.pot').write_text('msgctxt "desc/weapon/rifle"\nmsgid "Rifle"\n'
                                     'msgctxt "desc/ammo/ball"\nmsgid "Ball"\n'
                                     'msgctxt "desc/stuff/flag"\nmsgid "Standard"\n'
                                     'msgctxt "desc/human/mp/red/man"\nmsgid "Soldier"')
        self.assertEqual(self.resources().names(),{'guard(red)':'Guard','rifle':'Rifle',
                         'ball':'Ball','flag':'Standard','mp/red/man':'Soldier'})

    def test_nested_art_absolute_and_relative_frames_and_crew_fallback(self):
        with ZipFile(self.scene/'art.pak','w') as z:
            z.writestr('unit_icon/gun(red).ebm',r'{frame "/interface/scene/unit_icon/art/Gun_00.tga"}')
            z.writestr('unit_icon/gun(blue).ebm',r'{frame "art\Gun_00.tga"}')
            z.writestr('unit_icon/art/gun_00.tga',b'gun')
            z.writestr('portrait/leader.tga',b'face')
        breed=self.mod/'resource/set/breed/mp/red/man.set'
        breed.parent.mkdir(parents=True)
        breed.write_text('; {portrait incorrect}\n{portrait "Leader"}')
        files=self.resources()
        for name in ('gun(Red)','gun(blue)'):
            self.assertEqual(files.icon(name,crew=['mp/red/man']),
                             ['scene/unit_icon/art/gun_00.tga',crc32(b'gun')])
        self.assertIsNone(files.icon('guard(red)'))
        self.assertEqual(files.icon('guard(red)',crew=['mp/red/man']),
                         ['scene/portrait/leader.tga',crc32(b'face')])

    def test_multiplayer_icon_does_not_shadow_a_conquest_portrait(self):
        base=self.game/'resource/interface'
        base.mkdir(parents=True)
        with ZipFile(base/'scene.pak','w') as pack:
            pack.writestr('scene/portrait_squad/team_00.png',b'portrait')
        folder=self.scene/'unit_icon'
        folder.mkdir()
        (folder/'team_00.png').write_bytes(b'button')
        self.assertEqual(self.resources().icon('team'),['scene/portrait_squad/team_00.png',crc32(b'portrait')])

    def test_landscape_button_keeps_aspect_and_native_portrait_fills_card(self):
        canvas=Surface(None,1,171,213)
        title='Regiment of mounted infantry'
        lines=Planner.card_art(canvas,Image.new('RGB',(144,72),'red'),title)
        self.assertEqual(' '.join(lines),title)
        self.assertEqual(len(lines),2)
        self.assertIn((163*82,(255,0,0)),canvas.img.getcolors())
        Planner.card_art(canvas,Image.new('RGB',(128,164),'red'),title)
        self.assertEqual(canvas.img.getcolors(),[(171*213,(255,0,0))])
