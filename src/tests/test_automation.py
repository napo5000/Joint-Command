"""Exercise panel matching and menu safety with in-memory images and mocked input."""
from concurrent.futures import Future
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np
from PIL import Image

import handoff
import transfer


class IconTests(TestCase):
    def setUp(self):
        self.rng=np.random.default_rng(42)
        self.host=self.rng.integers(40,210,(48,112),dtype=np.uint8)

    def panel(self,host,guest):
        def bitmap(_,path):
            if path.startswith('pages/'):
                return self.host
            frames=host if '/host_' in path else [guest]*3
            index=int(path[-5])
            if index>=len(frames):
                raise KeyError(path)
            return frames[index]
        with patch.object(handoff,'ZipFile'), patch.object(handoff,'bitmap',bitmap), \
                patch.object(handoff,'labels',side_effect=[[('host',{'unit_icon/host'})],
                                                          [('guest',{'unit_icon/guest'})]]):
            return handoff.Panel(Path('.'),None,None)

    @staticmethod
    def screen(icon):
        screen=np.full((720,1280),36,dtype=np.uint8)
        h,w=icon.shape
        screen[300:300+h,42:42+w]=icon
        return screen

    def test_host_exclusion_uses_guest_match_threshold(self):
        guest=(self.host+self.rng.normal(0,26,self.host.shape)).clip(0,255).astype(np.uint8)
        score=cv2.matchTemplate(self.host,guest,cv2.TM_CCOEFF_NORMED)[0,0]
        self.assertTrue(.86<score<.90)
        self.assertLess(cv2.absdiff(self.host,guest).mean(),26)
        panel=self.panel([self.host]*3,guest)
        self.assertIsNone(panel.find(self.screen(self.host),1))

    def test_host_veto_covers_different_sizes_scales_and_states(self):
        other=self.rng.integers(40,210,self.host.shape,dtype=np.uint8)
        for factor in (1,.75,.8):
            for state in range(3):
                with self.subTest(factor=factor,state=state):
                    frames=[other]*3
                    frames[state]=self.host
                    icon=cv2.resize(self.host,None,fx=factor,fy=factor)
                    guest=icon[5:29,14:70].copy()
                    panel=self.panel(frames,guest)
                    self.assertIsNone(panel.find(self.screen(icon),1))
                    self.assertEqual(panel.find(self.screen(guest),1)[1],'guest')

    def test_missing_host_art_fails_closed(self):
        panel=self.panel([],self.host)
        self.assertIsNone(panel.find(self.screen(self.host),1))

    def test_badge_ignores_weapon_and_world_marker_at_both_scales(self):
        raw=self.rng.integers(40,210,(48,48),dtype=np.uint8)
        badge=handoff.badge('squad/eng_infantry',raw)
        panel=handoff.Panel.__new__(handoff.Panel)
        panel.host_icons={}
        panel.remaining={'ally':1}
        panel.entries=[('ally','squad/eng_infantry',[badge,255-badge,255-badge])]
        for scale in (1,1.5):
            screen=np.zeros((int(1440*scale),int(2560*scale)),np.uint8)
            icon=cv2.resize(badge,None,fx=scale,fy=scale)
            h,w=icon.shape
            screen[940:940+h,180:180+w]=icon
            self.assertIsNone(panel.find(screen,scale))
            x,y=int(30*scale),int(1156*scale)
            screen[y:y+h,x:x+w]=icon
            hit=panel.find(screen,scale)
            self.assertEqual(hit[2],(x,y,w,h))
            self.assertFalse(handoff.selected(hit,screen))
            screen[y:y+h,x:x+w]=255-icon
            self.assertTrue(handoff.selected(hit,screen))

    def test_recheck_before_recipient_click(self):
        app=transfer.Transfer(None)
        self.addCleanup(app.worker.shutdown)
        app.panel=Mock()
        app.panel.possible_host.return_value=True
        app.step='recipient'
        app.scale=1
        app.hit=(1,'guest',(42,300,112,48),[],self.host)
        frame=Image.fromarray(self.screen(self.host))
        with patch.object(transfer,'screenshot',return_value=(frame,0)), \
                patch.object(transfer,'click') as click, patch.object(transfer,'recognize') as ocr:
            app.advance(None,None)
        click.assert_not_called()
        ocr.assert_not_called()
        self.assertIn('host squad',app.warning)


class MenuTests(TestCase):
    def test_launch_without_input_assistance(self):
        import manager
        app=Mock(reload_pending=True)
        with patch.object(manager,'launch_game') as launch:
            manager.Manager.begin_launch(app,'JC Test A')
        launch.assert_called_once_with()
        self.assertIn('JC Test A',app.ready)
        self.assertEqual(app.transfer.mock_calls,[])

    def setUp(self):
        self.lines={'load':[(800,400)],'delete':[(210,400)],'conquest 12':[(300,80)]}
        self.app=transfer.Transfer(None)
        self.addCleanup(self.app.worker.shutdown)
        self.app.open_save('"Conquest 12"')
        self.window=(1,1,0,0,1280,720)
        self.pos=(1,1)
        self.app.expected=self.window,self.pos
        self.game=self.enterContext(patch.object(transfer,'game',return_value=self.window))
        self.pointer=self.enterContext(patch.object(transfer,'pointer',return_value=self.pos))
        self.key=self.enterContext(patch.object(transfer,'key',return_value=0))
        self.click=self.enterContext(patch.object(transfer,'click',return_value=True))
        self.enterContext(patch.object(transfer,'screenshot',return_value=(object(),0)))

    def queue_menu(self):
        self.app.job=Future()
        self.app.job.set_result(self.lines)

    def test_exact_title_and_unique_normalized_match(self):
        for title in ('Conquest 1-2','Conquest12','Conquest 1','Delete','Load'):
            self.assertIsNone(transfer.menu_action(self.lines,title))
        self.assertEqual(transfer.menu_action(self.lines,'Conquest 12'),('select',(300,80)))
        self.lines['conquest 1-2']=[(300,100)]
        self.assertIsNone(transfer.menu_action(self.lines,'Conquest 12'))
        self.assertIsNone(transfer.menu_action(self.lines,'Conquest 1-2'))

    def test_navigation_preserves_ocr_titles(self):
        with patch.object(transfer,'recognize',new=Mock()) as ocr, \
                patch.object(self.app.worker,'submit'):
            self.app.tick()
        self.assertTrue(ocr.call_args.kwargs['exact'])
        lines={'load conquest':[(40,40)],'create conquest':[(50,50)]}
        self.assertEqual(transfer.menu_action(lines,'Conquest 12'),('list',(40,40)))
        lines['cancel']=[(10,10)]
        self.assertIsNone(transfer.menu_action(lines,'Conquest 12'))

    def test_row_click_never_authorizes_load(self):
        self.queue_menu()
        self.app.tick()
        self.assertFalse(self.app.target)
        self.assertIn('press Load',self.app.warning)
        self.game.return_value=None
        self.app.tick()
        self.game.return_value=self.window
        self.pointer.return_value=(300,100)
        self.app.tick()
        self.click.assert_called_once_with(self.window,(300,80),self.pos)
        self.assertIsNone(transfer.menu_action(self.lines,'Conquest 12',True))

    def test_discard_results_on_manual_click_or_expiry(self):
        self.queue_menu()
        self.key.side_effect=lambda code: -1 if code==1 else 0
        self.app.tick()
        self.assertIsNone(self.app.job)
        self.key.side_effect=None
        self.app.until=0
        self.queue_menu()
        self.app.tick()
        self.assertIsNone(self.app.job)
        self.click.assert_not_called()
