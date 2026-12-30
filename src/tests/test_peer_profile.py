import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from peer_profile import decode_profile, local_profile, PIXELS
from session import Session


class ProfileTests(unittest.TestCase):
    def test_cache_and_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'avatar.png'
            with patch('peer_profile.steam_account',return_value=('Player',path)):
                self.assertEqual(decode_profile(local_profile()),('Player',None))
                Image.new('RGB',(184,184),'red').save(path)
                msg=local_profile()
                self.assertEqual(set(msg),{'kind','name','avatar'})
                self.assertEqual(decode_profile(msg),('Player',bytes([255,0,0])*(PIXELS//3)))
                path.write_bytes(b'broken')
                self.assertEqual(decode_profile(local_profile()),('Player',None))

    def test_invalid_input(self):
        self.assertEqual(decode_profile(dict(name='A\nB',avatar='!'*36864)),('AB',None))
        self.assertEqual(decode_profile(dict(name=[],avatar='a'*99999)),('',None))

    def test_profiles_before_rosters(self):
        host,guest=Session(),Session()
        self.addCleanup(host.close)
        self.addCleanup(guest.close)
        with patch('session.local_profile',return_value=dict(kind='profile',name='Taylor',steam_id='76561197960265738')):
            guest.join(host.host('127.0.0.1'))
            for peer in (host,guest):
                self.assertEqual(peer.events.get(timeout=4)['kind'],'connected')
            guest.announce_faction('eng')
            deadline=time.monotonic()+4
            while time.monotonic()<deadline and not (host.peer_faction and guest.peer_profile):
                time.sleep(.02)
            self.assertEqual(host.peer_faction,'eng')
            for peer in (host,guest):
                self.assertEqual(peer.peer_profile,('Taylor',None))
                self.assertEqual(peer.peer_steam_id,76561197960265738)
                self.assertTrue(peer.events.empty())
            host.close()
            self.assertEqual(host.peer_steam_id,0)
            self.assertIsNone(host.peer_profile)
            self.assertIsNone(host.peer_faction)
