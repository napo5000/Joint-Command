"""Exercise the local bridge without loading a DLL or contacting another process."""
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
import json
import mmap
import os
import struct

import native_bridge as bridge
import native_runtime as runtime
import test_conquest
from conquest import join,Save
from detection import GameState
from slots import fingerprint


class BridgeTests(TestCase):
    def setUp(self):
        f=test_conquest.TestCommand()
        f.setUp()
        self.addCleanup(f.doCleanups)
        path=join(f.host,f.guest,f.root,native=True)
        dest=f.root/'123'/'campaign'/path.name
        dest.parent.mkdir(parents=True)
        dest.write_bytes(path.read_bytes())
        self.save=Save(dest)
        self.meta=json.loads(path.with_name('commanders.json').read_text())
        self.pid=os.getpid()
        self.win=lambda:[(1,self.pid)]
        self.menu=lambda:GameState(True,None,15,-1,(22,1,'123'))
        self.memory=mmap.mmap(-1,bridge.CHANNEL_SIZE,tagname=rf'Local\JointCommand.GOH.3.{self.pid}')
        self.addCleanup(self.memory.close)
        bridge.HEADER.pack_into(self.memory,0,bridge.MAGIC,self.pid,0,0,51,51,bridge.ticks(),0,0)

    def launch(self,ally='Guest',sandbox=False):
        request=bridge.Launch(self.save,self.meta,'Round',sandbox,ally)
        self.addCleanup(request.close)
        return request

    def status(self,n):
        struct.pack_into('<ii',self.memory,8,0,n)

    def test_manual_options_keep_ally_and_transfer_ledger(self):
        for load, select, flags in [(True,True,3),(False,True,19),(True,False,35),(False,False,51)]:
            with self.subTest(load=load,select=select):
                request=bridge.Launch(self.save,self.meta,'Round',False,'Guest',76561197960265738,
                                      auto_load=load,auto_map=select)
                try:
                    request.update(self.win,self.menu)
                    fields=bridge.REQUEST.unpack_from(self.memory,32)
                    self.assertEqual(fields[5:11],(flags,2,1,0,0,0))
                    self.assertEqual(fields[-1].rstrip(b'\0'),b'Guest')
                    self.assertEqual(struct.unpack_from('<Q',self.memory,848)[0],76561197960265738)
                    self.status(5)
                    self.memory[4096+413]=2
                    self.assertEqual(request.observations()[413],2)
                finally:
                    request.close()
        for invalid in (16,32,48,67):
            with self.assertRaises(ValueError):
                bridge.payload(self.save.path,self.save.digest,(0,)*5,invalid,5,123)

    def test_manual_invites_keep_unit_assignments_and_reset_per_lobby(self):
        steam=76561197960265738
        for enabled in (True, False, True):
            request=bridge.Launch(self.save,self.meta,'Round',False,'Guest',steam,auto_invite=enabled)
            try:
                request.update(self.win,self.menu)
                fields=bridge.REQUEST.unpack_from(self.memory,32)
                self.assertEqual(fields[5:11],(3,2,1,0,0,0))
                self.assertEqual(fields[-1].rstrip(b'\0'),b'Guest')
                self.assertEqual(struct.unpack_from('<Q',self.memory,848)[0],steam if enabled else 0)
                self.status(5)
                self.memory[4096+413]=2
                self.assertEqual(request.observations()[413],2)
            finally:
                request.close()

    def test_direct_launch_and_return(self):
        req=self.launch()
        req.invitee=76561197960265738
        req.update(self.win,self.menu)
        self.assertEqual(struct.unpack_from('<Q',self.memory,848)[0],req.invitee)
        self.assertTrue(req.ticket)
        self.assertEqual(bridge.read(self.memory,self.pid).action,1)
        payload=bridge.REQUEST.unpack_from(self.memory,32)
        self.assertEqual(payload[2].rstrip(b'\0'),b'123')
        self.assertEqual(payload[3].rstrip(b'\0'),self.save.path.stem.encode())
        self.assertEqual(payload[4],self.save.digest.encode())
        self.assertEqual(struct.unpack_from('<I',self.memory,844)[0],os.getpid())
        self.assertEqual(payload[5:11],(3,2,1,0,0,0))
        self.assertEqual(payload[-1].rstrip(b'\0'),b'Guest')
        self.assertFalse(req.finish(self.save))
        self.status(3)
        self.assertFalse(req.finish(self.save))
        self.status(5)
        self.memory[4096+413]=2
        self.assertEqual(req.observations()[413],2)
        struct.pack_into('<I',self.memory,840,3)
        self.assertFalse(req.observations())
        struct.pack_into('<I',self.memory,840,4)
        self.assertFalse(req.finish(SimpleNamespace(path=self.save.path.with_name('other.sav'))))
        self.assertFalse(req.finish(self.save))
        changed=SimpleNamespace(path=self.save.path,digest='a'*64,info={'playedGames':'1'})
        with self.assertRaisesRegex(ValueError,'still saving'):
            req.finish(changed)
        slot=self.save.path
        self.save.write(slot.parent.parent,slot.stem,dict(self.save.info,playedGames='1'),self.save.army).replace(slot)
        saved=Save(slot)
        self.assertTrue(req.finish(saved))
        self.assertEqual(bridge.read(self.memory,self.pid).action,3)
        self.assertEqual(self.memory[776:840],saved.digest.encode())
        self.assertFalse(req.finish(saved))
        self.status(10)
        req.next_check=0
        self.assertEqual(req.update(self.win,self.menu)[0],10)
        self.assertTrue(req.done)
        self.assertEqual(struct.unpack_from('<Q',self.memory,40)[0],0)

    def pending_return(self):
        req=self.launch()
        req.update(self.win,self.menu)
        self.status(8)
        slot=self.save.path
        self.save.write(slot.parent.parent,slot.stem,dict(self.save.info,playedGames='1'),self.save.army).replace(slot)
        self.assertTrue(req.finish(Save(slot)))
        return req

    def test_delayed_game_frame_keeps_only_verified_return_leased(self):
        req=self.pending_return()
        start=req.return_deadline-bridge.RETURN_WAIT_MS
        for elapsed in (3500,7000,10500):
            with patch.object(bridge,'ticks',return_value=start+elapsed):
                req.next_check=0
                self.assertIsNone(req.update(self.win,self.menu))
                self.assertEqual(bridge.read(self.memory,self.pid).action,3)
                ticket,lease=struct.unpack_from('<QQ',self.memory,32)
                self.assertEqual(ticket,req.ticket)
                self.assertEqual(lease,start+elapsed+5000)
        self.status(10)
        req.next_check=0
        self.assertEqual(req.update(self.win,self.menu)[0],10)
        self.assertTrue(req.done)

    def test_pending_return_timeout_does_not_extend_forever(self):
        req=self.pending_return()
        start=req.return_deadline-bridge.RETURN_WAIT_MS
        for tick in range(start,req.return_deadline,4000):
            with patch.object(bridge,'ticks',return_value=tick):
                req.next_check=0
                req.update(self.win,self.menu)
        self.assertEqual(struct.unpack_from('<Q',self.memory,40)[0],req.return_deadline)
        with patch.object(bridge,'ticks',return_value=req.return_deadline):
            req.next_check=0
            with self.assertRaisesRegex(ValueError,'main menu'):
                req.update(self.win,self.menu)
        self.assertEqual(struct.unpack_from('<Q',self.memory,40)[0],req.return_deadline)

    def test_pending_return_never_renews_cancelled_or_invalid_request(self):
        req=self.pending_return()
        original=self.memory[:840]
        now=req.return_deadline-bridge.RETURN_WAIT_MS+1000
        for offset,value in ((40,bytes(8)),(40,struct.pack('<Q',now-1)),(32,bytes(8)),
                             (12,struct.pack('<i',7)),(776,b'!')):
            with self.subTest(offset=offset),patch.object(bridge,'ticks',return_value=now):
                self.memory[:840]=original
                self.memory[offset:offset+len(value)]=value
                prior=self.memory[:840]
                req.next_check=0
                with self.assertRaisesRegex(ValueError,'main menu'):
                    req.update(self.win,self.menu)
                self.assertEqual(self.memory[:840],prior)
        req.close()
        req.update(self.win,self.menu)
        self.assertEqual(struct.unpack_from('<Q',self.memory,40)[0],0)

    def test_declined_return_has_distinct_guidance_from_declined_load(self):
        req=self.launch()
        req.update(self.win,self.menu)
        lease=self.memory[40:48]
        with patch.object(bridge,'ticks',return_value=bridge.ticks()+1000):
            req.next_check=0
            self.assertIsNone(req.update(self.win,self.menu))
            self.assertEqual(self.memory[40:48],lease)
        self.status(-2)
        req.next_check=0
        with self.assertRaisesRegex(ValueError,'load request'):
            req.update(self.win,self.menu)
        req.close()
        req=self.pending_return()
        self.status(-2)
        req.next_check=0
        with self.assertRaisesRegex(ValueError,'main menu'):
            req.update(self.win,self.menu)

    def test_lease_cancellation_and_wrong_ticket(self):
        req=self.launch()
        req.update(self.win,self.menu)
        self.status(4)
        with self.assertRaisesRegex(ValueError,'pending'):
            self.launch().update(self.win,self.menu)
        req.close()
        other=self.launch()
        other.update(self.win,self.menu)
        self.assertNotEqual(req.ticket,other.ticket)
        self.status(5)
        struct.pack_into('<Q',self.memory,32,req.ticket)
        self.assertFalse(other.observations())
        self.assertFalse(other.finish(self.save))
        other.next_check=0
        with self.assertRaisesRegex(ValueError,'responding'):
            other.update(self.win,self.menu)
        other.close()
        self.assertGreater(struct.unpack_from('<Q',self.memory,40)[0],0)

    def test_open_next_battle_reuses_minimized_game_and_loads_new_save(self):
        import goh_window
        game=[(11,self.pid,0,0,0,0)]
        with patch.object(goh_window,'game_windows',return_value=game), \
                patch.object(goh_window,'minimized',return_value=True), \
                patch.object(goh_window,'show_window') as restore, \
                patch.object(goh_window,'activate') as activate, \
                patch('subprocess.Popen') as steam,patch('os.startfile') as uri:
            tickets=set()
            for day in (1,2):
                goh_window.launch_game()
                req=bridge.Launch(self.save,self.meta,str(day),False,'Guest')
                self.addCleanup(req.close)
                req.update(goh_window.game_windows,self.menu)
                self.assertEqual(req.pid,self.pid)
                self.assertEqual(req.next_battle,day)
                self.assertNotIn(req.ticket,tickets)
                tickets.add(req.ticket)
                data=bridge.REQUEST.unpack_from(self.memory,32)
                self.assertEqual(data[4],self.save.digest.encode())
                self.assertEqual(data[5],3)
                self.status(5)
                slot=self.save.path
                info=dict(self.save.info,playedGames=str(day))
                self.save.write(slot.parent.parent,slot.stem,info,self.save.army).replace(slot)
                self.save=Save(slot)
                self.assertTrue(req.finish(self.save))
                self.status(10)
                req.next_check=0
                self.assertEqual(req.update(goh_window.game_windows,self.menu)[0],10)
                self.assertTrue(req.done)
            self.assertEqual(restore.call_count,2)
            self.assertEqual(activate.call_count,2)
            steam.assert_not_called()
            uri.assert_not_called()

    def test_menu_profile_and_sandbox(self):
        with self.assertRaisesRegex(ValueError,'More than one'):
            self.launch().update(lambda:[(1,self.pid),(2,self.pid+1)],self.menu)
        with self.assertRaisesRegex(ValueError,'profile'):
            self.launch().update(self.win,lambda:GameState(True,None,0,-1,(2,7,'999')))
        with self.assertRaisesRegex(ValueError,'save changed'):
            bridge.submit(self.memory,self.pid,self.save.path,'0'*64)
        self.launch().update(self.win,GameState)
        self.assertFalse(bridge.read(self.memory,self.pid).action)
        req=self.launch(sandbox=True)
        req.invitee=76561197960265738
        req.update(self.win,self.menu)
        self.assertEqual(struct.unpack_from('<Q',self.memory,848)[0],0)
        self.assertEqual(bridge.REQUEST.unpack_from(self.memory,32)[5],7)
        self.assertFalse(req.observations())

    def test_unchanged_stale_or_cancelled_round_cannot_return_to_menu(self):
        req=self.launch()
        req.update(self.win,self.menu)
        self.status(4)
        self.assertFalse(req.finish(self.save))
        wrong=SimpleNamespace(path=self.save.path,digest='f'*64,info={'playedGames':'7'})
        self.assertFalse(req.finish(wrong))
        self.status(7)
        req.next_check=0
        req.update(self.win,self.menu)
        self.assertTrue(req.done)
        self.assertFalse(req.finish(self.save))
        self.assertEqual(bridge.read(self.memory,self.pid).action,0)

    def test_unverified_ally_never_enables_transfer(self):
        req=self.launch(ally='')
        self.assertIn('manually',req.warning)
        req.update(self.win,self.menu)
        self.assertEqual(bridge.REQUEST.unpack_from(self.memory,32)[5:11],(1,0,0,0,0,0))

    def test_party_request(self):
        from conquest import join_party,ownership
        from debrief import controllers
        from test_debrief import trophy
        f=test_conquest.TestCommand()
        f.setUp()
        self.addCleanup(f.doCleanups)
        guests=[f.guest,f.fixture('rus',1),f.fixture('fra',3)]
        seats=[('Red',76561197960265738),('Blue',76561197960265739),('Green',76561197960265740)]
        for n in (2,3):
            path=join_party(f.host,guests[:n],f.root,rules=None,grant=None,
                            revisions=[g.digest for g in guests[:n]],native=True)
            meta=json.loads(path.with_name('commanders.json').read_text())
            dest=self.save.path.parent/path.name
            dest.write_bytes(path.read_bytes())
            save=Save(dest)
            self.assertEqual(ownership(meta,save.army),[i for i in range(n+1) for _ in range(2)])
            req=bridge.Launch(save,meta,'Round',allies=seats[:n])
            req.update(self.win,self.menu)
            self.assertEqual(req.flags,11)
            self.assertEqual(struct.unpack_from('<QI',self.memory,848),(seats[0][1],n-1))
            for i,(name,steam) in enumerate(seats[1:n]):
                record=bridge.EXTRA.unpack_from(self.memory,864+i*288)
                self.assertEqual(record[:5],(2,1,0,0,0))
                self.assertEqual(record[5].rstrip(b'\0'),name.encode())
                self.assertEqual(record[6],steam)
            self.status(5)
            self.memory[4096+811]=n+1
            self.memory[4096+812]=n+5
            evidence=controllers(trophy(),req.observations())
            self.assertEqual(ownership(dict(meta,controllers=evidence),trophy()),[n,n])
            req.close()
            manual=bridge.Launch(save,meta,'Round',allies=seats[:n],auto_invite=False,auto_map=False)
            try:
                manual.update(self.win,self.menu)
                self.assertEqual(manual.flags,11|bridge.MANUAL_MAP)
                self.assertEqual(struct.unpack_from('<QI',self.memory,848),(0,n-1))
                for i,(name,_) in enumerate(seats[1:n]):
                    record=bridge.EXTRA.unpack_from(self.memory,864+i*288)
                    self.assertEqual(record[:5],(2,1,0,0,0))
                    self.assertEqual(record[5].rstrip(b'\0'),name.encode())
                    self.assertEqual(record[6],0)
                self.status(5)
            finally:
                manual.close()
            for wrong in ([('Red',0)]*n,[(s[0],seats[0][1]) for s in seats[:n]]):
                fallback=bridge.Launch(save,meta,'Round',allies=wrong)
                self.assertEqual(fallback.flags,1)
                self.assertFalse(fallback.extras)
                self.assertIn('manually',fallback.warning)
            with self.assertRaisesRegex(ValueError,'Reconnect'):
                bridge.Launch(save,meta,'Round',allies=seats[:n-1])

    def test_unsupported_build_or_stale_process_cannot_arm_request(self):
        self.status(-1)
        with self.assertRaisesRegex(ValueError,'Unsupported'):
            self.launch().update(self.win,self.menu)
        self.status(0)
        struct.pack_into('<Q',self.memory,24,bridge.ticks()-4010)
        self.launch().update(self.win,self.menu)
        self.assertFalse(bridge.read(self.memory,self.pid).action)


class RuntimeTests(TestCase):
    def test_result_focus_and_windows_fallback(self):
        import goh_window
        root=Mock()
        root.wm_frame.return_value='0xff'
        with patch.object(goh_window,'foreground',return_value=213), \
             patch.object(goh_window,'activate',side_effect=[True,False]) as activate, \
             patch.object(goh_window,'flash') as flash:
            goh_window.present_results(root)
            root.deiconify.assert_called_once()
            activate.assert_called_once_with(255)
            root.focus_force.assert_called_once()
            flash.assert_not_called()
            goh_window.present_results(root)
            root.focus_force.assert_called_once()
            flash.assert_called_once_with(255,True)

    def test_opt_in_install_and_verified_removal(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=runtime.directory(root)
            folder.mkdir(parents=True)
            source=root/'JointCommandRuntime.dll'
            source.write_bytes(b'test runtime')
            target=folder/'dxgi.dll'
            game=folder/'call_to_arms.exe'
            game.write_bytes(b'test instance')
            with patch.multiple(runtime,RUNTIME_HASH=fingerprint(source),GAME_HASH=fingerprint(game)):
                target.write_bytes(b'existing graphics plugin')
                for remove in (True,False):
                    with self.assertRaisesRegex(ValueError,'Another'):
                        runtime.configure(root,root,remove)
                    self.assertEqual(target.read_bytes(),b'existing graphics plugin')
                target.unlink()
                runtime.configure(root,root)
                self.assertTrue(runtime.available(root))
                self.assertEqual(target.read_bytes(),source.read_bytes())
                target.write_bytes(b'previous runtime')
                with patch.object(runtime,'PREVIOUS_RUNTIME',fingerprint(target)):
                    runtime.configure(root,root)
                    self.assertTrue(runtime.available(root))
                runtime.configure(root,root,True)
                self.assertFalse(target.exists())
                game.write_bytes(b'another game build')
                with self.assertRaisesRegex(ValueError,'unsupported'):
                    runtime.configure(root,root)
                self.assertFalse(target.exists())

    def test_automatic_setup_defers_and_respects_removal(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            folder=runtime.directory(root)
            folder.mkdir(parents=True)
            source=root/'JointCommandRuntime.dll'
            source.write_bytes(b'test runtime')
            game=folder/'call_to_arms.exe'
            game.write_bytes(b'test instance')
            with patch.multiple(runtime,RUNTIME_HASH=fingerprint(source),GAME_HASH=fingerprint(game),PACKAGE=root), \
                 patch.object(runtime,'running',return_value=True) as running, \
                 patch.object(runtime,'ensure_installed',return_value='') as mod, \
                 patch('tkinter.messagebox.showinfo'):
                self.assertTrue(runtime.provision(root,root)[1])
                self.assertFalse(runtime.available(root))
                running.return_value=False
                self.assertFalse(runtime.provision(root,root)[1])
                self.assertTrue(runtime.available(root))
                self.assertEqual(runtime.provision(root,root),('',False))
                self.assertEqual(mod.call_count,3)
                self.assertEqual(runtime.setup(root,root,True),0)
                runtime.provision(root,root)
                self.assertFalse(runtime.available(root))
                self.assertEqual(runtime.setup(root,root),0)
                self.assertFalse((root/'runtime-disabled').exists())
