"""Small fixtures matching installed MACE, Valour and Domino resource layouts."""
from struct import pack
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import numpy as np

from equipment import Equipment
from planner import unit_members
from preview3d import Viewer, geometry
from specifications import SoldierStats


def resources(entries):
    return SimpleNamespace(files={key:(1,) for key in entries},read=entries.__getitem__)


class ModPreviewTests(TestCase):
    def test_multiplayer_xp_uses_the_full_preset_and_saved_rank(self):
        stats=SoldierStats(resources({'set/breed/presets/perks/custom.inc':b'''
            (define "veterancy_lvl_0_extra"
                ("vet" args 9 19 29)
                ("vet_mp" args 3 7 15)
            )
            (define "concealed"
                {"stealth"}
            )
            (define "custom_rank" ("tier_table"))
            (define "tier_table" ("vet_mp" args -1 0 2.5 10))
        '''}))
        data='{perks ("concealed")} {veterancy ("veterancy_lvl_0_extra")}'
        self.assertEqual(stats.veterancy(data),'0 (0.0 / 3.0 XP)')
        saved='{Human "crew" 0x21 {Extender "vitality" {Veterancy 1}} {Score 4.5}}'
        rows=stats.rows(data,'{Inventory 0x21}',set(),saved=saved)
        self.assertIn(('Veterancy','1 (4.5 / 7.0 XP)',''),rows)
        self.assertIn(('  Stealth','',''),rows)
        self.assertEqual(stats.veterancy(data,'{Veterancy 3} {Score 15}'),'3 (15.0 XP)')
        self.assertEqual(stats.veterancy(data,'{Veterancy 2}'),'2')
        self.assertEqual(stats.veterancy('{veterancy ("custom_rank")}','{Score 2.49}'),
                         '2 (2.49 / 2.5 XP)')
        self.assertFalse(any(k=='Veterancy' for k,_,_ in stats.rows(data,data,set(),dead=True)))

    def test_variant_inherits_weapon_and_overrides_magazine(self):
        files=resources({'set/stuff/rifle/ak47_type56':b'{from "ak47" {filling "ammo type56" 20}}',
                         'set/stuff/rifle/ak47':b'{entity "ak47"} {filling "ammo ak47" 30} {mass 4.6}',
                         'set/stuff/bazooka/uk-piat.weapon':b'{entity "piat"}',
                         'set/stuff/rifle/loop':b'{from "loop"}'})
        equipment=Equipment(files,{})
        self.assertEqual(equipment.entity('ak47_type56'),'ak47')
        rows=equipment.rows('ak47_type56',set())
        self.assertIn(('Magazine Size','20',''),rows)
        self.assertIn(('Weight','4.6 kg',''),rows)
        self.assertEqual(equipment.entity('weapon uk-piat'),'piat')
        self.assertEqual(equipment.entity('uk-piat weapon'),'piat')
        self.assertEqual(equipment.entity('loop'),'loop')

    def test_domino_inventory_and_entity_names(self):
        breed=b'''{breed {skin "PRC_Rifleman2"} {head prc_cap}
            ; {item "disused" filled}
            {item  "sks_type56" filling "sks type56 ammo" 10}
            {item "sks type56 ammo" 50 5}}'''
        files=resources({'set/breed/mp/prc/era1950/reg_lmgassist.set':breed,
                         'set/stuff/rifle/sks_type56':b'{entity "sks"} {filling "ammo sks" 10}',
                         'set/stuff/head/prc_cap':b'{entity "pla_cap"}'})
        unit=dict(crew=['MP/prc/era1950/reg_lmgassist'],vehicle=None,vehicles=[])
        row=next(unit_members(files,unit,[],[],None))
        self.assertEqual(row[-1][:4],(True,'prc_rifleman2','prc_cap','sks_type56'))
        equipment=Equipment(files,{})
        self.assertEqual(equipment.entity('prc_cap'),'pla_cap')
        self.assertEqual(equipment.entity('sks_type56'),'sks')
        self.assertIn(('Magazine Size','10',''),equipment.rows('sks_type56',set()))
        saved='{Inventory 0x8000 {box {item "sks_type56" {cell 0 0}}}}'
        self.assertEqual(next(unit_members(files,unit,['0x8000'],[saved],0))[-1],row[-1])
        for inv in (row[4],saved):
            self.assertIn(('Weapon','sks type56',''),SoldierStats(files).rows(row[4],inv,set()))

    def test_definition_selects_sibling_model_with_shared_basename(self):
        folder='humanskin/mp/fra-en-legion-mgun/'
        definition=folder+'fra-en-legion-mgun.def'
        target=folder+'fra-legion-mgun.mdl'
        files=resources({'entity/'+definition:b';{Extension "old.mdl"}\r{Extension "Fra-Legion-Mgun.mdl"}',
                         'entity/'+target:b'', 'entity/humanskin/other/fra-legion-mgun.mdl':b''})
        viewer=Viewer.__new__(Viewer)
        viewer.files=files
        viewer.overrides={key.removeprefix('entity/'):key for key in files.files}
        viewer.models,viewer.definitions,viewer.resolved={},{},{}
        viewer.pack=Mock()
        viewer.pack.return_value.infolist.return_value=[]
        self.assertEqual(viewer.model_path('entity/humanskin','fra-en-legion-mgun'),target)

    def test_old_mesh_layouts_and_head_relative_skin(self):
        for stride in (32,40,48,56):
            skin=stride in (40,56)
            raw=[1.,2.,-30.]+([1.,0.] if skin else [])+[0.,0.,1.,.25,.75]+([0.]*4 if stride>=48 else [])
            data=(b'EPLYBNDSMESH'+pack('<III',0,0,1)+b'base.mtlVERT'+pack('<IHH',3,stride,7)
                  +pack('<%df'%len(raw),*raw)*3+b'INDX'+pack('<IHHH',3,0,1,2))
            pose=Mock() if skin else None
            if pose:
                pose.weights.return_value=(1,0,1)
            verts,indices,material=next(geometry(data,pose))
            self.assertEqual(material,'base.mtl')
            self.assertEqual(list(indices),[0,1,2])
            self.assertEqual(list(verts[0,3:8]),[0.,0.,1.,.25,.75])
            matrix=np.diag([1.,-1.,1.,1.])
            matrix[3,2]=32.
            Viewer.transform(verts,matrix,pose,0)
            self.assertEqual(list(verts[0,:3]),[1.,-2.,2.])

    def test_vehicle_camera_ignores_unused_padding_vertex(self):
        # Valour's Lorraine 39 has a final, unindexed vertex around 1e29.
        data=(b'EPLYBNDSMESH'+pack('<III',0,0,1)+b'body.mtlVERT'+pack('<IHH',4,32,7)
              +b''.join(pack('<8f',x,0,0,0,0,1,0,0) for x in (-40,0,40,1e29))
              +b'INDX'+pack('<IHHH',3,0,1,2))
        viewer=Viewer.__new__(Viewer)
        viewer.model_path=Mock(return_value='lorraine39/lorraine39l.mdl')
        viewer.read=Mock(side_effect=[b'{VolumeView "body.ply"}',data])
        viewer.ctx=viewer.texture=viewer.program=Mock()
        viewer.resources=[]
        _,bounds=viewer.meshes('entity/-vehicle','lorraine39',None)
        self.assertEqual(np.max(bounds,axis=0)[0],40)
