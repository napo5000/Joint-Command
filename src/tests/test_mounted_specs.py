from struct import pack
from types import SimpleNamespace
from unittest import TestCase

from equipment import Equipment
from preview3d import animated_attachments, components, entity_path, geometry, inline_model
from soldier_pose import skeleton
from specifications import SoldierStats, breed_source


def resources(entries):
    return SimpleNamespace(files={key:(1,) for key in entries},read=entries.__getitem__)


class MountedSpecsTests(TestCase):
    def test_material_length_and_optional_color(self):
        for color in (b'',b'\xe6\xe6\xe6\x19'):
            name=b'x'*31+b'.mtl'
            data=(b'EPLYBNDSMESH'+pack('<IIII',0,0,1,0)+color+bytes([len(name)])+name+
                  b'VERT'+pack('<IHH',3,32,7)+bytes(96)+b'INDX'+pack('<IHHH',3,0,1,2))
            self.assertEqual(next(geometry(data))[2],name.decode())

    def test_inline_skin_with_shared_meshes_and_hidden_head(self):
        files=resources({'properties/human/human_skin.ext':b"""
            {bone "body" {parameters "Voxels=0;"} {bone "hand2r"}}
            (define "part" {LODView {VolumeView "/entity/[_all_models]/%obj.ply"}
                                    {VolumeView "/entity/[_all_models]/%obj_lod_1.ply"}})
        """})
        text=inline_model(files,"""{Skeleton {bone "basis"
            (include "/properties/human/human_skin.ext")
            {bone "skin" ("part" obj(coat))}
            {bone "head_r1" ("part" obj(head))}
            {bone "head_r2" ("part" obj(alternate)) {visibility 0}}
        }}""")
        self.assertEqual([entity_path('humanskin/example',f) for f,_ in components(text)],
                         ['[_all_models]/coat.ply','[_all_models]/head.ply'])
        parents,_=skeleton(animated_attachments(text,{'right_hand':True}))
        self.assertEqual(parents['right_hand'],'hand2r')
        self.assertEqual(parents['hand2r'],'body')

    def test_vehicle_included_mobility_and_weapons(self):
        files=resources({'entity/-vehicle/test/a.def':b"""
            {game_entity (include "a.ext") {mass 38500}
             ; {weapon "old"}
             {weapon "besa"} {weapon "besa"} {bone "turret" {speed 1}}}
        """,'entity/-vehicle/test/a.ext':b'("mobility_tank" speed(26) reverse(3) power(350) fuel(681))'})
        stats=SoldierStats(files)
        self.assertEqual(stats.vehicle_rows('A'),[('Mass','38500 kg',''),('Road speed','26 km/h',''),
            ('Reverse','3 km/h',''),('Engine','350 hp',''),('Fuel capacity','681 L',''),
            ('Armament','besa × 2','')])
        self.assertEqual(stats.vehicle_rows('unknown'),[])

    def test_relative_ability_and_melee(self):
        files=resources({'set/breed/mp/test/ability.inc':b'(define "basic" {"melee" lvl_2} {"bow" lvl_elite})',
                         'set/ability/melee.set':b'{level "lvl_2" {strength 0.24} {agility 0.57}}',
                         'set/ability/skill_bow.set':b'{level "lvl_elite" {stand {accuracy 1.26}}}'})
        data=breed_source('(include "ability.inc") ("basic")','set/breed/mp/test/soldier.set')
        rows=SoldierStats(files).rows(data,data,set())
        self.assertIn(('  Melee strength','0.24',''),rows)
        self.assertIn(('  Bow','elite','1.26'),rows)

    def test_weapon_uses_parent_folder_presets_and_uncounted_fill(self):
        files=resources({'set/stuff/arms/base.pattern':b'("load") {filling "old ammo" 10}',
                         'set/stuff/arms/.presets':b'(define "load" {range 85})',
                         'set/stuff/other/.presets':b'(define "load" {range 1})',
                         'set/stuff/other/test':b'{from "pattern base" {filling "ammo grenade"}}'})
        rows=Equipment(files,{}).rows('test',set())
        self.assertIn(('Maximum Range','85 m',''),rows)
        self.assertIn(('Calibre','grenade',''),rows)
        self.assertFalse(any(k=='Magazine Size' for k,_,_ in rows))
