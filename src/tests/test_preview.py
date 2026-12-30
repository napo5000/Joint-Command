import unittest
from types import SimpleNamespace
from unittest.mock import patch

import manager
from catalog import Resources
from planner import Planner
from preview3d import lineup,slot_x
from specifications import SoldierStats


class PreviewTests(unittest.TestCase):
    def test_reference_layouts(self):
        for n,pitch in ((9,130),(4,300)):
            view=lineup(n)
            xs=[slot_x(i,view,1,(0,0))*565 for i in range(n)]
            self.assertAlmostEqual(xs[-1],-xs[0])
            self.assertAlmostEqual(xs[1]-xs[0],pitch,delta=3)
        for pos in (0,4,8):
            view=lineup(9,pos)
            self.assertEqual(slot_x(pos,view,1,(0,0)),0)
            self.assertAlmostEqual(slot_x(pos+1,view,1,(0,0))*565,362,delta=2)

    def test_camera_motion(self):
        p=SimpleNamespace(subjects=[None]*9,focus_slot=0,transition=(1.,lineup(9)))
        with patch('planner.time.monotonic',side_effect=[1.,1.13,1.27]):
            start,middle,end=[Planner.camera_view(p) for _ in range(3)]
        self.assertEqual(start,lineup(9))
        self.assertGreater(start[0],middle[0])
        self.assertLess(middle[1],end[1])
        self.assertEqual(end,lineup(9,0))
        self.assertIsNone(p.transition)

    def test_camera_drag(self):
        p=SimpleNamespace(a=SimpleNamespace(u=lambda x:x))
        Planner.reset_camera(p)
        def point(x,y):
            return SimpleNamespace(x=x,y=y)
        Planner.begin_camera(p,point(0,0),False)
        Planner.camera_drag(p,point(3,0))
        self.assertTrue(p.click_candidate)
        Planner.camera_drag(p,point(3,1))
        Planner.camera_drag(p,point(0,0))
        self.assertFalse(p.click_candidate)
        p.zoom=2
        Planner.camera_drag(p,point(-100,500))
        self.assertAlmostEqual(p.angle,.1)
        self.assertAlmostEqual(p.tilt,.5)
        Planner.camera_drag(p,point(-100,2500))
        self.assertEqual(p.tilt,1.5)
        Planner.reset_camera(p)
        Planner.begin_camera(p,point(0,0),True)
        Planner.camera_drag(p,point(451,373))
        self.assertFalse(p.click_candidate)
        self.assertAlmostEqual(p.pan[1],-.1)
        self.assertAlmostEqual(p.pan[2],.25)
        pivot=p.pan
        Planner.begin_camera(p,point(0,0),False)
        Planner.camera_drag(p,point(90,0))
        self.assertEqual(p.pan,pivot)

    def test_folded_mp40(self):
        from equipment import Equipment
        files=Resources(manager.game_root(),'')
        self.addCleanup(files.close)
        equipment=Equipment(files,files.names())
        rows=equipment.rows('mp40_folded',set())
        self.assertEqual([v for _,v,_ in rows[:9]],['9mm MP38/40 Magazine','535 RPM','280 m/s',
            '55.0 HP','490 HP','32','3 s','80 m','4.0 kg'])
        self.assertIn(('  Penetration',('4 mm','3 mm','0 mm'),''),rows)
        self.assertIn(('  Health Damage',('47 HP','23 HP','12 HP'),''),rows)
        self.assertIn(('  Spread',('0.39 m','0.75 m','1.94 m'),''),rows)
        self.assertIn(('  Spread',('100%','111%','125%','143%'),''),rows)
        collapsed=equipment.rows('mp40_folded',{'Damage Table'})
        self.assertFalse(any(k=='  Penetration' for k,_,_ in collapsed))

    def test_day_one_specs(self):
        files=Resources(manager.game_root(),'')
        self.addCleanup(files.close)
        stats=SoldierStats(files)
        for breed,hp,stamina in [('nco','400','125'),('officer','600','200')]:
            data=files.read('set/breed/mp/ger/mid/'+breed+'.set').decode('latin1')
            rows=stats.rows(data,data,set())
            self.assertIn(('  HP',hp,'0.1'),rows)
            self.assertIn(stamina,[value for _,value,_ in rows])
            self.assertNotIn('  HP',[name for name,_,_ in stats.rows(data,data,{'Stats'})])
            if breed=='nco':
                self.assertIn(('  RPG','2','0.80'),rows)
                self.assertIn(('  Rifle','2','0.78'),rows)
                self.assertIn(('Weapon','MP 40',''),rows)
