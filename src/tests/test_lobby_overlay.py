from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import lobby_overlay as hud


class OverlayTests(TestCase):
    def setUp(self):
        self.app=SimpleNamespace(role='host',net=SimpleNamespace(connected=False),
                                 invite='',round_id=None,waiting=None,returned=None,
                                 preparing=None,building=False,other=None,winfo_id=lambda:1)

    def test_invite_disconnect_and_leave(self):
        a=self.app
        self.assertIsNone(hud.lobby_status(a))
        a.invite='invitation'
        self.assertEqual(hud.lobby_status(a),'Waiting for player to join...')
        a.net.connected=True
        a.other=object()
        self.assertIn('automatic merge',hud.lobby_status(a))
        a.planning_warning='Stage I over budget'
        self.assertIn('Cannot merge',hud.lobby_status(a))
        a.net.connected=False
        self.assertEqual(hud.lobby_status(a),'Waiting for player to join...')
        a.invite=''
        self.assertIsNone(hud.lobby_status(a))
        a.role='guest'
        a.net.connected=True
        self.assertIsNone(hud.lobby_status(a))

    def test_dot_cycle_and_steady_ready(self):
        a=self.app
        a.invite='invitation'
        overlay=hud.LobbyOverlay()
        overlay.draw=Mock()
        with patch.object(hud,'game_window',return_value=(123,1,0,0,1920,1080)), \
             patch.object(hud,'minimized',return_value=False), patch.object(hud,'at_point'), \
             patch.object(hud,'root_window',return_value=123), patch.object(hud,'monotonic_ns') as clock:
            for ms in (0,399,400,800,1200):
                clock.return_value=ms*1_000_000
                overlay.tick(a)
            frames=[call.args[0] for call in overlay.draw.call_args_list]
            self.assertEqual(len({im.size for im in frames}),1)
            self.assertEqual([im.tobytes() for im in frames],
                [hud.strip(hud.lobby_status(a),1920,1080,n).tobytes() for n in (1,2,3,1)])
            self.assertEqual(len({im.tobytes() for im in frames}),3)
            a.net.connected=True
            a.other=object()
            overlay.tick(a)
            clock.return_value+=400_000_000
            overlay.tick(a)
            self.assertEqual(overlay.draw.call_count,5)

    def test_follow_window_and_hide(self):
        a=self.app
        a.invite='invitation'
        overlay=hud.LobbyOverlay()
        overlay.draw=Mock()
        with patch.object(hud,'game_window',return_value=(123,1,100,200,1920,1080)) as window, \
             patch.object(hud,'minimized',return_value=False) as minimized, \
             patch.object(hud,'root_window',return_value=123), patch.object(hud,'at_point'):
            overlay.tick(a)
            overlay.tick(a)
            overlay.draw.assert_called_once()
            image,pos=overlay.draw.call_args.args
            self.assertEqual((pos.x,pos.y),(160,203))
            self.assertLess(image.width,400)
            window.return_value=(123,1,-1920,50,1920,1080)
            overlay.tick(a)
            self.assertEqual(overlay.draw.call_args.args[1].x,-1860)
            minimized.return_value=True
            overlay.tick(a)
            self.assertIsNone(overlay.last)
            minimized.return_value=False
            overlay.tick(a)
            a.round_id='Joint battle'
            overlay.tick(a)
            self.assertIsNone(overlay.last)
