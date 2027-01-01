"""Disposable, separate GOH profiles over the real session transport."""
from decimal import Decimal
import gc
import time
from types import SimpleNamespace
import slots
import session as transport
import unittest
from unittest.mock import patch

import manager as m
import party
import test_conquest
from conquest import Army,Save
from detection import GameState
from slots import active


def poll_transport(app):
    # Match Manager.poll even on ticks with no inbound events.
    if isinstance(app.net,party.Party):
        app.net.flush()
    while not app.net.events.empty():
        app.event(app.net.events.get_nowait())


class PartyTests(unittest.TestCase):
    def setUp(self):
        # Finalize Tk variables from the previous disposable windows on the
        # UI thread, before a socket worker can trigger cyclic collection.
        gc.collect()
        # These windows never run Tk's mainloop or its idle collection.
        # Keep new widget cycles off the socket threads until shutdown too.
        if gc.isenabled():
            gc.disable()
            self.addCleanup(gc.enable)
        self.addCleanup(gc.collect)
        f=test_conquest.TestCommand()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root=f.root
        self.out=self.root/'out'
        self.enterContext(patch.multiple(m,HOME=self.root,OUT=self.out))
        self.enterContext(patch.object(m,'game_windows',return_value=[]))
        self.enterContext(patch.object(m,'game_started',return_value=None))
        self.enterContext(patch.object(m.native_runtime,'available',return_value=False))
        self.enterContext(patch.object(m.Planner,'state'))
        self.enterContext(patch.object(m.Planner,'focus_force'))
        for i in range(4):
            (self.root/'profiles'/str(i+100)/'campaign').mkdir(parents=True)
        info=dict(f.host.info,mp='1200',ap='1000',rp='10',sp='5',resources='3')
        path=self.out/'Campaigns'/'100'
        path.mkdir(parents=True)
        self.source=Save(f.host.write(path,'Friends',info,Army()))

    def client(self,i):
        a=m.Manager()
        a.withdraw()
        self.addCleanup(a.shutdown)
        a.profile.set(str(100+i))
        a.party_name=f'Friend {i+1}'
        if i:
            a.switch('guest')
        return a

    def drain(self,until):
        deadline=time.monotonic()+10
        while not until():
            for app in self.apps:
                poll_transport(app)
            if until():
                return
            if time.monotonic()>deadline:
                self.fail([(app.seat,app.note,app.error,app.ready,app.sent,app.preparing) for app in self.apps])
            time.sleep(.01)

    def lobby(self,n):
        self.apps=[self.client(i) for i in range(n)]
        host=self.apps[0]
        self.enterContext(patch.object(m.Session,'internet',lambda s:s.host('127.0.0.1')))
        host.select_campaign(self.source,commanders=n)
        self.assertRegex(host.invite,r'^JC4[A-Za-z0-9]+$')
        for g in self.apps[1:]:
            g.code.set(host.invite)
            g.connect()
        self.drain(lambda:all(a.other for a in self.apps[1:]))
        self.apps.sort(key=lambda a:a.seat)
        party.update_board(host)
        self.drain(lambda:all(len(a.board)==n for a in self.apps[1:]))
        for i,a in enumerate(self.apps):
            self.assertEqual((a.party_size,a.seat),(n,i))
            self.assertEqual(len(a.party_members()),n)
            self.assertEqual(a.rules['economy']['total'],{2:275,3:184,4:138}[n])
        return host

    def ready(self,app):
        if app.role=='host':
            app.open_host_planner()
        else:
            app.build_army()
        editor=app.planner
        if not editor.model.army.rows:
            editor.model.recruit('single_officer(usa)',1)
        app.finish_planning(editor,True)

    def round(self,n):
        h=self.lobby(n)
        for app in self.apps[:-1]:
            self.ready(app)
        self.drain(lambda:all(s.roster for s in list(h.net.seats.values())[:-1]))
        self.assertFalse(h.other)
        with self.assertRaises(ValueError):
            h.prepare()
        self.ready(self.apps[-1])
        self.drain(lambda:h.net.complete and not any(a.syncing for a in self.apps))
        self.assertTrue(h.other)
        self.assertEqual(len({a.local.path for a in self.apps}),n)
        session=(1,2,'100')
        h.read_game=lambda:GameState(True,None,10,-1,session)
        h.prepare()
        self.drain(lambda:h.reload_pending)
        self.assertTrue(all(a.preparing for a in self.apps[1:]))
        h.read_game=lambda:GameState(False,('Friends',h.local.path),30,10,session)
        h.check_reload()
        self.drain(lambda:all(a.round_id==h.round_id for a in self.apps[1:]))
        self.assertEqual(h.plan[0],[1]+[1]*n)
        battle=Save(h.local.path)
        self.assertEqual(len(battle.army.rows),n)
        price=int(h.rules['factions']['usa']['units']['single_officer(usa)']['mp'])
        self.assertEqual(Decimal(battle.info['mp']),1200-price*n)
        battle.info.update(playedGames='1',mp=str(1200-price*n+120))
        battle.write(self.root,'Friends',battle.info,battle.army).replace(h.local.path)
        h.returned=m.pending(h.local.path.parent)
        h.read_game=lambda:GameState(True,None,40,-1,session)
        self.assertIsNotNone(h.returned)
        h.recover()
        self.assertTrue(h.waiting)
        if n==4:
            # Lose one acknowledgement. Reopen on all machines and require only
            # the already-installed personal receipt, never a second reward.
            g=self.apps[-1]
            result_path=h.result_paths[-1]
            original=result_path.read_bytes()
            try:
                result_path.write_bytes(h.result_paths[0].read_bytes())
                with self.assertRaisesRegex(ValueError,'result changed'):
                    h.send_return()
                receipt=h.net.seats[3].receipt
                with self.assertRaisesRegex(ValueError,'result changed'):
                    party.received(h,3,dict(battle=h.record.parent.name,result_id=receipt))
                self.assertFalse(h.record.with_name('delivered-3').exists())
            finally:
                result_path.write_bytes(original)
            self.apps.remove(g)
            self.drain(lambda:h.record.with_name('delivered-2').exists())
            self.assertTrue(h.waiting)
            g.event(g.net.events.get(timeout=5))
            digest=g.local.digest
            allocation=h.net.allocation
            current=h.local.path
            h.leave()
            for a in self.apps[1:]+[g]:
                a.leave()
            self.apps.append(g)
            h.profile.set('102')
            h.read_game=lambda:GameState(False,('Friends',current),50,40,session)
            h.detect_host(force=True)
            self.assertEqual(h.party_size,4)
            self.assertEqual(h.profile.get(),'100')
            h.host()
            self.assertEqual(h.net.allocation,allocation)
            self.assertEqual(len(h.result_paths),3)
            self.assertTrue(h.waiting)
            for guest in reversed(self.apps[1:]):
                guest.code.set(h.invite)
                guest.connect()
                self.drain(lambda:guest.local)
            self.drain(lambda:not h.waiting and all(a.local for a in self.apps))
            self.assertEqual([a.seat for a in self.apps],[0,1,2,3])
            self.assertEqual(g.local.digest,digest)
        self.drain(lambda:not h.waiting)
        self.assertTrue(h.record.with_name('delivered').exists())
        self.assertIsNone(active(h.local,self.out))
        # The host already has verified results. Show all armies even before
        # anyone opens the next planner or re-advertises their balances.
        expected=[tuple((key,stage) for key,stage,_ in a.local.army.rows) for a in self.apps]
        self.assertEqual([r.shown[0] for r in h.roster_views],expected)
        party.update_board(h)
        for a in self.apps:
            self.assertEqual(a.local.info['playedGames'],'1')
            self.assertEqual(Decimal(a.local.info['mp']),Decimal(1320)/n-price)
            self.assertEqual(len(a.local.army.rows),1)
        h.auto_sync(100)
        h.auto_sync(103)
        self.drain(lambda:all(g.other and g.other.info['playedGames']=='1' for g in self.apps[1:]))
        self.assertTrue(all(a.party_size==n for a in self.apps))
        self.drain(lambda:all([r.shown[0] for r in a.roster_views]==expected for a in self.apps))

        # Verify the host and guests can actually merge the next round.
        for a in self.apps:
            self.ready(a)
        self.drain(lambda:h.net.complete and not any(g.syncing for g in self.apps))
        h.read_game=lambda:GameState(True,None,60,-1,session)
        h.prepare()
        self.drain(lambda:h.reload_pending)
        again=Save(h.local.path)
        self.assertEqual(len(again.army.rows),n)
        self.assertEqual(Decimal(again.info['mp']),1320-price*n)

    def reconnect_during_load(self,finished):
        h=self.lobby(3)
        _,a,b=self.apps
        self.ready(h)
        with patch.object(m,'persona',return_value='Red  Fox'):
            self.ready(a)
        self.ready(b)
        self.drain(lambda:h.net.complete and not any(g.syncing for g in self.apps))
        self.assertEqual(h.net.seats[1].name,'Red Fox')
        self.assertEqual(h.net.seats[1].persona,'Red  Fox')
        session=(1,2,'100')
        h.read_game=lambda:GameState(True,None,10,-1,session)
        h.prepare()
        self.drain(lambda:h.reload_pending)
        self.assertEqual(h.reload_pending[1],a.preparing)
        b.leave()
        self.drain(lambda:not h.net.complete)
        if finished:
            battle=Save(h.local.path)
            battle.info['seed']='980'
            battle.write(self.root,'Friends',battle.info,battle.army).replace(h.local.path)
            h.local=Save(h.local.path)
            self.assertTrue(slots.verify_prepared(h.local,h.reload_pending[0]))
            battle.info['playedGames']='1'
            battle.write(self.root,'Friends',battle.info,battle.army).replace(h.local.path)
        else:
            h.read_game=lambda:GameState(False,('Friends',h.local.path),30,10,session)
        b.code.set(h.invite)
        b.connect()
        self.drain(lambda:b.recovery)
        b.auto_sync(100)
        b.auto_sync(103)
        self.drain(lambda:h.net.complete and a.round_id and b.round_id)
        self.assertEqual(a.round_id,h.round_id)
        self.assertEqual(b.round_id,h.round_id)
        self.assertIsNone(h.reload_pending)
        if finished:
            self.assertTrue(h.returned)
            with patch.object(slots,'_finish',side_effect=OSError('interrupted return')):
                with self.assertRaisesRegex(OSError,'interrupted return'):
                    h.recover()
            self.assertEqual(h.local.info['seed'],'980')
            h.resume_return()
            self.assertTrue(h.waiting)
            self.assertEqual(h.local.info['seed'],self.source.info['seed'])
            self.drain(lambda:not h.waiting)
            self.assertTrue(all(g.local.info['playedGames']=='1' for g in self.apps))
        else:
            self.assertTrue(h.prepared_army)
            b.leave()
            self.drain(lambda:not h.net.complete)
            b.code.set(h.invite)
            b.connect()
            self.drain(lambda:b.recovery)
            b.next_scan=0
            b.auto_sync(200)
            b.auto_sync(203)
            self.drain(lambda:b.round_id==h.round_id)
            self.assertIn('manually',h.transfer.warning)
            self.assertIsNone(h.reload_pending)

    def test_reconnect_while_loading(self):
        self.reconnect_during_load(False)

    def test_reconnect_after_missed_load(self):
        self.reconnect_during_load(True)

    def test_disconnect_after_merge_before_publication(self):
        h=self.lobby(4)
        for a in self.apps:
            self.ready(a)
        self.drain(lambda:h.net.complete and not any(g.syncing for g in self.apps))
        h.prepare()
        publish=m.publish_new
        def disconnect(*args,**kwargs):
            h.net.seats[3].link.connected=False
            return publish(*args,**kwargs)
        with patch.object(m,'publish_new',side_effect=disconnect):
            with self.assertRaisesRegex(ValueError,'disconnected'):
                self.drain(lambda:h.reload_pending)
        self.assertFalse(h.managed.exists())
        self.assertIsNone(h.preparing)
        self.assertFalse(any(s.accepted or s.roster for s in h.net.seats.values()))
        self.assertFalse(list(self.out.glob('Joint */slot-change.json')))

    def test_disconnect_during_prepare(self):
        h=self.lobby(3)
        for a in self.apps:
            self.ready(a)
        self.drain(lambda:h.net.complete and not any(g.syncing for g in self.apps))
        h.prepare()
        g=self.apps[2]
        g.leave()
        self.drain(lambda:not h.preparing and not self.apps[1].sent)
        self.assertIsNone(h.other)
        self.assertFalse(h.managed.exists())
        g.code.set(h.invite)
        g.connect()
        self.drain(lambda:g.other and h.net.all_connected)
        self.assertEqual(g.seat,2)
        self.assertIsNotNone(g.local)
        self.assertFalse(h.net.complete)
        for guest in self.apps[1:]:
            self.ready(guest)
        self.drain(lambda:h.net.complete)
        self.assertTrue(h.other)

    def test_three(self):
        self.round(3)

    def test_absent_player_does_not_hold_up_connected_players(self):
        h=self.lobby(3)
        _,a,b=self.apps
        for player in self.apps:
            self.ready(player)
        self.drain(lambda:h.net.complete and not any(g.syncing for g in self.apps))
        session=(1,2,'100')
        h.read_game=lambda:GameState(True,None,10,-1,session)
        h.prepare()
        self.drain(lambda:h.reload_pending)
        h.read_game=lambda:GameState(False,('Friends',h.local.path),30,10,session)
        h.check_reload()
        self.drain(lambda:a.round_id and b.round_id)
        b.leave()
        self.drain(lambda:not h.net.complete)
        current=Save(h.local.path)
        current.info.update(playedGames='1',mp=str(Decimal(current.info['mp'])+120))
        current.write(self.root,'Friends',current.info,current.army).replace(h.local.path)
        h.read_game=lambda:GameState(True,None,40,-1,session)
        h.last_check=0
        h.poll_results(time.monotonic())
        self.assertTrue(h.returned)
        h.poll_results(h.detected+4)
        self.drain(lambda:h.record.with_name('delivered-1').exists())
        self.assertEqual(h.report.gains['mp'],'40')
        self.assertEqual(a.report.gains['mp'],'40')
        self.assertTrue(h.waiting)
        b.code.set(h.invite)
        b.connect()
        self.drain(lambda:b.recovery)
        b.auto_sync(100)
        b.auto_sync(103)
        self.drain(lambda:not h.waiting)
        self.assertEqual(b.report.gains['mp'],'40')
        self.assertEqual(b.local.info['playedGames'],'1')

    def test_four(self):
        self.round(4)


    def test_targeted_share(self):
        h=self.lobby(4)
        _,a,b,c=self.apps
        choices=iter([3,1,0,3,2,0])
        menus=[]
        def select(editor,panel):
            rows=[w for w in panel.winfo_children() if isinstance(w,m.tk.Button)]
            by_seat={int(w['text'].strip()[1])-1:w for w in rows}
            menus.append(list(by_seat))
            by_seat[next(choices)].invoke()
        with patch.object(m.Planner,'wait_window',select), patch.object(m.Planner,'grab_set'):
            for p in (a,b,c):
                p.build_army()
            a.planner.model.recruit('single_officer(usa)',0)
            a.share_squad(a.planner,0)
            self.drain(lambda:not a.planner.model.sharing)
            self.assertFalse(a.planner.model.army.rows)
            self.assertFalse(b.planner.model.army.rows)
            self.assertEqual(c.planner.model.army.rows[0][:2],('single_officer(usa)',0))
            h.open_host_planner()
            c.share_squad(c.planner,0)
            self.drain(lambda:not c.planner.model.sharing)
            self.assertEqual(h.planner.model.army.rows[0][:2],('single_officer(usa)',0))
            h.share_squad(h.planner,0)
            self.drain(lambda:not h.planner.model.sharing)
            self.assertEqual(b.planner.model.army.rows[0][:2],('single_officer(usa)',0))
            self.assertFalse(h.planner.model.army.rows)
            self.assertEqual(menus,[[0,2,3],[1],[0,1,2],[3],[1,2,3],[0]])
            for p in self.apps:
                p.finish_planning(p.planner,False)

    def test_shared_code_rejects_duplicate_and_protects_absent_players(self):
        h=self.lobby(3)
        expected=h.net.identities.copy()
        _,a,b=self.apps
        extra=self.client(3)
        self.apps.append(extra)
        extra.profile.set(a.profile.get())
        extra.code.set(h.invite)
        extra.connect()
        self.drain(lambda:not extra.connecting)
        self.assertIn('already connected',extra.error)
        self.assertTrue(h.net.all_connected)
        self.assertIsNone(extra.other)
        b.leave()
        self.drain(lambda:not h.net.seats[2].joined)
        extra.profile.set('103')
        extra.connect()
        self.drain(lambda:not extra.connecting)
        self.assertIn('full',extra.error)
        self.assertIsNone(extra.other)
        b.code.set(h.invite)
        b.connect()
        self.drain(lambda:b.other and h.net.all_connected)
        self.assertEqual(b.seat,2)
        self.assertEqual(h.net.identities,expected)



class BroadcastTests(unittest.TestCase):
    def test_rejoin_previews_belong_to_one_campaign_snapshot(self):
        seat=party.Seat(transport.Session(),True)
        seat.link.connected=True
        net=party.Party.__new__(party.Party)
        net.seats={1:seat}
        app=SimpleNamespace(net=net,waiting=None,party_size=3)
        party.send_campaign(app,dict(kind='army',snapshot='after'),None)
        seat.stages=(('captured_gun',0),)
        seat.balances={'mp':'12'}
        party.send_campaign(app,dict(kind='army',snapshot='after'),None,only=1)
        self.assertEqual(seat.stages,(('captured_gun',0),))
        self.assertEqual(seat.balances,{'mp':'12'})
        party.send_campaign(app,dict(kind='army',snapshot='new'),None)
        self.assertEqual(seat.stages,())
        self.assertIsNone(seat.balances)

    def test_next_campaign_retries_without_another_inbound_event(self):
        net=party.Party.__new__(party.Party)
        net.listener=transport.Session()
        net.events=net
        net.seats={i:party.Seat(transport.Session(),True) for i in range(1,4)}
        for s in net.seats.values():
            s.link.connected=True
        busy=net.seats[2].link.out
        for _ in range(busy.maxsize):
            busy.put_nowait(dict(kind='synced'))
        app=SimpleNamespace(net=net,waiting=None,party_size=4)
        party.send_campaign(app,dict(kind='army',snapshot='next'),None)
        self.assertEqual(len(net.seats[2].pending),1)
        for _ in range(busy.maxsize):
            self.assertEqual(busy.get_nowait()['kind'],'synced')
        poll_transport(app)
        for i,s in net.seats.items():
            self.assertEqual(s.link.out.get_nowait(),dict(kind='army',snapshot='next',
                             seat=i,commanders=4,protocol=3))
            self.assertTrue(s.link.out.empty())
            self.assertFalse(s.pending)

    def test_busy_seat_cannot_block_cancellation_or_round_confirmation(self):
        net=party.Party.__new__(party.Party)
        net.seats={i:party.Seat(transport.Session(),True,object(),str(i),True) for i in range(1,4)}
        for s in net.seats.values():
            s.link.connected=True
        busy=net.seats[2].link.out
        for i in range(50):
            busy.put_nowait(dict(kind='board',snapshot='a',number=i))
        self.assertEqual(busy.qsize(),1)
        self.assertEqual(busy.get_nowait()['number'],49)
        for i in range(8):
            busy.put_nowait(dict(kind='synced'))
        app=SimpleNamespace(net=net,preparing='round',other=object(),revision='1')
        party.cancel(app,'prepare')
        self.assertIsNone(app.other)
        self.assertFalse(any(s.accepted or s.roster for s in net.seats.values()))
        for i,s in net.seats.items():
            s.revision=str(i)
        net.put_nowait(dict(kind='ready',name='next'))
        revoked=dict(kind='sync_error',battle='next',reason='Prepared save changed')
        net.put_nowait(revoked)
        for i in range(8):
            self.assertEqual(busy.get_nowait()['kind'],'synced')
        net.flush()
        for i,s in net.seats.items():
            self.assertEqual(s.link.out.get_nowait()['kind'],'cancelled')
            self.assertEqual(s.link.out.get_nowait(),dict(kind='ready',name='next',revision=str(i)))
            self.assertEqual(s.link.out.get_nowait(),revoked)
            self.assertFalse(s.pending)
