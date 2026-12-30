import unittest
from unittest.mock import patch
from pathlib import Path
import time
import manager as m
import test_conquest
from session import Session, roster, result, unpack


class TestExchange(unittest.TestCase):
    def test_relay_outage_is_distinct_from_waiting_for_ally(self):
        host=Session()
        self.addCleanup(host.close)
        with patch.object(host.done,'wait',return_value=True),patch('session.socket.create_connection') as connect:
            connect.side_effect=ConnectionRefusedError('Unavailable')
            host.relay(True,b'pin',b'token')
            self.assertEqual(host.events.get_nowait(),dict(kind='relay_error',reason='Unavailable'))
            connect.side_effect=None
            connect.return_value.__enter__.return_value.recv.side_effect=TimeoutError('No ally yet')
            host.relay(True,b'pin',b'token')
            self.assertTrue(host.events.empty())

    def local_pair(self):
        self.enterContext(patch('session.local_profile',side_effect=lambda:dict(kind='profile',name='Test')))
        host,guest=Session(),Session()
        self.addCleanup(host.close)
        self.addCleanup(guest.close)
        code=host.host('127.0.0.1')
        guest.join(code)
        for peer in (host,guest):
            self.assertEqual(peer.events.get(timeout=4)['kind'],'connected')
        return host,guest,code

    def test_mismatched_versions_block_both_peers_before_sync(self):
        from app_version import VERSION
        host,guest=Session(),Session()
        self.addCleanup(host.close)
        self.addCleanup(guest.close)
        guest.version='0.99'
        guest.join(host.host('127.0.0.1'))
        for peer in (host,guest):
            warning=peer.events.get(timeout=4)
            self.assertEqual(warning['kind'],'version_mismatch')
            for word in (VERSION,'0.99','Install the latest version'):
                self.assertIn(word,warning['reason'])
            self.assertFalse(peer.connected)
            self.assertIsNone(peer.peer_profile)
            self.assertTrue(peer.out.empty())

    def test_unlabelled_profile_never_opens_a_campaign(self):
        from session import frame
        from unittest.mock import Mock
        sock=Mock()
        raw=frame(dict(kind='profile',squad_share=1))
        sock.recv.side_effect=[raw[:4],raw[4:]]
        peer=Session()
        peer.pump(sock)
        self.assertFalse(peer.connected)
        self.assertIn('older or unknown',peer.events.get_nowait()['reason'])

    def test_incompatible_guest_does_not_consume_a_party_slot(self):
        from party import Party
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            host=Party(4,Path(tmp)/('a'*64+'.json'),'127.0.0.1')
            guest=Session()
            try:
                guest.identity=lambda campaign:'1'*32
                guest.version='0.99'
                guest.join(host.code)
                self.assertEqual(guest.events.get(timeout=4)['kind'],'version_mismatch')
                event=host.seats[1].link.events.get(timeout=4)
                self.assertEqual(event['kind'],'version_mismatch')
                self.assertEqual(host.identities,{})
                self.assertFalse(host.connected)
            finally:
                guest.close()
                host.close()

    def test_preview_burst_during_busy_ui(self):
        host,guest,_=self.local_pair()
        for n in range(40):
            guest.out.put(dict(kind='balances',snapshot='a',values={'mp':n}),timeout=3)
        guest.out.put(dict(kind='editing',based_on='a'),timeout=3)
        guest.out.put(dict(kind='balances',snapshot='a',values={'mp':41}),timeout=3)
        guest.out.put(dict(kind='faction',army='eng'),timeout=3)
        deadline=time.monotonic()+4
        while host.connected and not host.peer_faction and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertTrue(host.connected)
        self.assertEqual(host.peer_faction,'eng')
        self.assertEqual(host.events.get(timeout=1)['values'],{'mp':39})
        self.assertEqual(host.events.get(timeout=1)['kind'],'editing')
        self.assertEqual(host.events.get(timeout=1)['values'],{'mp':41})

    def test_simultaneous_multichunk_updates(self):
        from random import Random
        host,guest,_=self.local_pair()
        payload=Random(42).randbytes(300000).hex()
        host.out.put(dict(kind='army',scene=payload))
        guest.out.put(dict(kind='army',scene=payload[::-1]))
        for peer,expected in ((host,payload[::-1]),(guest,payload)):
            self.assertEqual(peer.events.get(timeout=5)['scene'],expected)

    def test_pending_control_packets_are_not_dropped(self):
        host,guest,_=self.local_pair()
        for n in range(24):
            guest.out.put(dict(kind='received',battle=n),timeout=3)
        deadline=time.monotonic()+3
        while not host.events.full() and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertTrue(host.events.full())
        for n in range(24):
            self.assertEqual(host.events.get(timeout=3),dict(kind='received',battle=n))
        self.assertTrue(host.connected)

    def test_reconnect_keeps_previous_events_off_new_connection(self):
        host,guest,code=self.local_pair()
        guest.announce_faction('ger')
        deadline=time.monotonic()+4
        while not host.peer_faction and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertTrue(host.can_share)
        guest.close()
        deadline=time.monotonic()+4
        while host.events.empty() and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertFalse(host.connected)
        self.assertFalse(host.can_share)
        self.assertIsNone(host.peer_profile)
        self.assertIsNone(host.peer_faction)
        previous=host.out
        replacement=Session()
        self.addCleanup(replacement.close)
        replacement.join(code)
        self.assertEqual(replacement.events.get(timeout=4)['kind'],'connected')
        self.assertIs(host.out,previous)
        self.assertEqual(host.events.get(timeout=4)['kind'],'lost')
        self.assertEqual(host.events.get(timeout=4)['kind'],'connected')
        self.assertIsNot(host.out,previous)

    def test_invite_bounds(self):
        from session import invitation
        guest=Session()
        with patch.object(guest,'start') as start:
            for payload in (bytes(32),bytes([255])*32,bytes(range(32))):
                guest.join(invitation(payload))
                start.assert_called_with(guest.relay,None,payload[:16],payload[16:])
            with self.assertRaises(ValueError):
                guest.join('JC3'+'z'*43)

    def test_one_shared_relay_invitation(self):
        host=Session()
        host.route=lambda sock:None
        with patch.object(host,'start') as listen:
            code=host.internet()
            self.assertRegex(code,r'^JC4[A-Za-z0-9]{43}$')
            listen.assert_called_once()
            pin,token=listen.call_args.args[-2:]
            for _ in range(3):
                guest=Session()
                with patch.object(guest,'start') as join:
                    guest.join(code)
                    self.assertTrue(guest.shared)
                    join.assert_called_once_with(guest.relay,None,pin,token)
            for bad in (code[:-1],code+'_','JC4'+'z'*43):
                with self.assertRaises(ValueError):
                    Session().join(bad)

    def test_discord_invites(self):
        import base64
        host,guest=Session(),Session()
        with patch.object(host,'start') as send,patch.object(guest,'start') as receive:
            code=host.internet()
            self.assertRegex(code,r'^JC3[A-Za-z0-9]{43}$')
            pin,token=send.call_args.args[-2:]
            guest.join(code)
            receive.assert_called_once_with(guest.relay,None,pin,token)
            guest.join('JC2'+base64.b32encode(pin+token).decode().rstrip('='))
            receive.assert_called_with(guest.relay,None,pin,token)
            legacy='JC1-'+base64.urlsafe_b64encode(pin+token).decode().rstrip('=')
            guest.join(legacy)
            receive.assert_called_with(guest.relay,None,pin,token)
            for bad in (code[:-1],code+'_',code[:5]+'-'+code[6:]):
                with self.assertRaises(ValueError):
                    guest.join(bad)

    def test_session(self):
        fixture=test_conquest.TestCommand()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.guest.info['name']='Ally'
        host,guest=Session(),Session()
        self.addCleanup(host.close)
        self.addCleanup(guest.close)
        code=host.host('127.0.0.1')
        self.assertRegex(code,r'^JC3[A-Za-z0-9]{52}$')
        guest.join(code)
        self.assertEqual(host.events.get(timeout=4)['kind'],'connected')
        self.assertEqual(guest.events.get(timeout=4)['kind'],'connected')
        guest.out.put(roster(fixture.guest,2))
        msg=host.events.get(timeout=4)
        self.assertNotIn('maps',msg)
        self.assertNotIn('path',msg)
        guest_army=unpack(msg)
        with patch.object(m,'OUT',fixture.root/'exports'):
            joint=m.join(fixture.host,guest_army,m.OUT,(2,msg['follow']))
            game=m.Save(joint)
            game.info.update(playedGames='1',rp='11')
            game.files['point_1_2']=b'updated terrain'
            game.write(fixture.root,joint.stem,game.info,game.army)
            battle,state=m.pending(fixture.root)
            p1,p2=m.split(battle,state,m.OUT,[])
            host.out.put(result(m.Save(p2)))
            recovered=unpack(guest.events.get(timeout=4))
            path=recovered.write(fixture.root,recovered.info['name'].strip('"'),recovered.info,recovered.army)
            self.assertEqual(m.Save(path).files,game.files)
            self.assertEqual(m.Save(path).info['rp'],'3')
            self.assertEqual(m.Save(path).info['army'],'eng')
            self.assertEqual(m.Save(p1).info['army'],'usa')
            guest.out.put({'kind':'received'})
            self.assertEqual(host.events.get(timeout=4)['kind'],'received')
