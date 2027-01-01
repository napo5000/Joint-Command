"""Online state transitions with real temporary saves and controlled packet delivery."""
from copy import copy
from decimal import Decimal
from queue import Queue
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import manager as m
from detection import GameState
import test_conquest
from client import initial_grant, sync_slot
from conquest import RESOURCES, Save, join, split
from delivery import receipt_path
from slots import active, replace


class OnlineTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(m,'game_windows',return_value=[]))
        fixture=test_conquest.TestCommand()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.root=fixture.root
        self.out=self.root/'out'
        self.folder=self.root/'client'
        self.enterContext(patch.object(m,'OUT',self.out))
        self.enterContext(patch.object(m,'persona',return_value='Guest'))
        self.host_save=Save(fixture.host.write(self.root,'Host',fixture.host.info,fixture.host.army))
        self.grant=initial_grant(self.host_save,self.out)
        draft=sync_slot(self.host_save,self.folder,self.out/'Client backups',faction='eng',grant=self.grant)
        self.assertEqual([draft.info[k] for k in RESOURCES],['96','350','4','1'])
        draft.army=fixture.guest.army
        draft.info.update(mp='70.125',ap='343',rp='2.5')
        self.guest_save=replace(draft,draft,self.out/'Client backups')
        self.host=self.peer('host',self.host_save)
        self.session=(1,2,self.host_save.path.parent.parent.name)
        self.host.read_game=Mock(return_value=GameState(True,None,100,-1,self.session))
        self.guest=self.peer('guest',None)
        self.connect()
        self.guest.publish()
        self.pipe(self.guest,self.host)
        self.pipe(self.host,self.guest)

    def peer(self,role,local):
        app=m.Manager.__new__(m.Manager)
        rules={'economy':dict(caps=[60,80,100,120,140],total=550),
               'factions':{side:{'units':{side+'_tank':{'cp':20},'scout':{'cp':3}}}
                           for side in ('usa','eng')}}
        app.__dict__.update(role=role,local=local,other=None,round_id=None,preparing=None,recovery=None,
            net=SimpleNamespace(out=Queue(),connected=True),transfer=Mock(warning=''),render=Mock(),
            sent=False,ready='',syncing=0,waiting=None,returned=None,note='',error='',snapshot=None,
            plan=[],planner=None,load_rules=Mock(),client_folder=lambda:self.folder,rules=rules,
            set_factions=Mock(),next_scan=0,rules_id=m.digest(rules),resources=None,return_id=None,
            reset_digest=None,grant=None,revision=None,ready_digest=None)
        return app

    def pipe(self,src,dst):
        packet=src.net.out.get_nowait()
        dst.event(packet)
        return packet

    def connect(self):
        self.host.event(dict(kind='connected'))
        self.guest.event(dict(kind='connected'))
        self.pipe(self.host,self.guest)

    def prepare(self):
        self.host.prepare()
        self.pipe(self.host,self.guest)
        self.pipe(self.guest,self.host)
        self.load_host()
        self.pipe(self.host,self.guest)
        self.assertEqual(self.host.round_id,self.guest.round_id)
        self.assertIsNotNone(self.host.round_id)

    def load_host(self):
        self.assertTrue(self.host.net.out.empty())
        self.host.transfer.start.assert_not_called()
        self.host.read_game.return_value=GameState(False,('Host',self.host_save.path),140,100,self.session)
        self.host.check_reload()

    def test_auto_prepare_once_at_main_menu_after_sync(self):
        host=self.host
        host.read_game.return_value=GameState(False,None,90,-1,self.session)
        host.auto_prepare(1)
        host.read_game.return_value=GameState(True,None,100,-1,self.session)
        host.sync_due=4
        host.auto_prepare(2)
        host.sync_due=None
        host.planning_warning='Over CP'
        host.auto_prepare(3)
        self.assertTrue(host.net.out.empty())
        host.planning_warning=''
        host.auto_prepare(4)
        host.auto_prepare(5)
        self.assertEqual(self.pipe(host,self.guest)['kind'],'prepare')
        self.assertTrue(host.net.out.empty())
        self.pipe(self.guest,host)
        self.load_host()
        self.assertEqual(self.pipe(host,self.guest)['kind'],'ready')

    def test_matching_workshop_assignment(self):
        self.host.orders_id=self.host.peer_orders='mod_1234|test'
        self.prepare()
        prepared=Save(self.host_save.path)
        self.assertEqual(prepared.info['mods'],'"mod_1234:0"')
        self.assertIn('jc_p2_1',prepared.army.text())
        self.host.transfer.start.assert_not_called()
        self.host.transfer.open_save.assert_not_called()

    def test_incompatible_assignment(self):
        self.host.orders_id='JointCommand|host'
        self.host.peer_orders='JointCommand|guest'
        self.prepare()
        self.assertNotIn('jc_p2_',Save(self.host_save.path).army.text())
        self.host.transfer.start.assert_not_called()

    def test_host_draft_spending_charged_once(self):
        from client import host_budget,host_roster
        host=self.host
        host.host_prompt=(host.local.path,host.local.digest)
        host.auto_prepare(1)
        self.assertTrue(host.net.out.empty())
        draft=host_budget(host.local,self.grant,self.out)
        draft.info['mp']='55.125'
        host.local=host_roster(draft,self.grant)
        host.host_confirmed=host.host_prompt
        self.prepare()
        self.assertEqual(Decimal(Save(host.local.path).info['mp']),Decimal('125.25'))

    def test_menu_rechecked_on_acceptance(self):
        self.host.prepare()
        self.pipe(self.host,self.guest)
        self.host.read_game.return_value=GameState()
        with self.assertRaisesRegex(ValueError,'main menu'):
            self.pipe(self.guest,self.host)
        self.assertEqual(self.pipe(self.host,self.guest)['kind'],'cancelled')
        self.assertEqual(Save(self.host_save.path).digest,self.host_save.digest)
        with self.assertRaisesRegex(ValueError,'main menu'):
            self.host.other=self.guest_save
            self.host.prepare()

    def test_disconnect_after_acceptance_never_commits_slot(self):
        self.host.prepare()
        self.pipe(self.host,self.guest)
        self.host.net.connected=False
        self.pipe(self.guest,self.host)
        self.assertIsNone(self.host.preparing)
        self.assertIsNone(active(self.host_save,self.out))
        self.assertEqual(Save(self.host_save.path).digest,self.host_save.digest)

    def test_reopened_draft_requires_host_confirmation(self):
        draft=m.host_budget(self.host_save,self.grant,self.out)
        draft.info['mp']='20'
        m.save_host_budget(draft,self.grant,self.out)
        self.host=self.peer('host',Save(self.host_save.path))
        self.host.read_game=Mock(return_value=GameState(True,None,100,-1,self.session))
        self.connect()
        self.guest.publish()
        self.pipe(self.guest,self.host)
        self.pipe(self.host,self.guest)
        self.host.auto_prepare(10)
        self.assertTrue(self.host.net.out.empty())
        self.assertEqual(self.host.balances['mp'],'20')
        with self.assertRaisesRegex(ValueError,'Ready'):
            self.host.prepare()
        self.host.local=m.host_roster(draft,self.grant)
        self.host.host_confirmed=self.host.host_prompt
        self.prepare()
        self.assertEqual(Decimal(Save(self.host_save.path).info['mp']),Decimal('90.125'))

    def test_host_can_cancel_or_discard_failed_draft_without_losing_slot(self):
        host=self.host
        editor=Mock(testing=False,saved_version=0)
        editor.model.version=1
        host.planner=editor
        with patch.object(m,'save_host_budget',side_effect=OSError('Disk full')), \
                patch.object(m.messagebox,'askyesno',side_effect=[False,True]):
            host.finish_planning(editor,False)
            self.assertIs(host.planner,editor)
            editor.destroy.assert_not_called()
            host.finish_planning(editor,False)
        editor.destroy.assert_called_once()
        self.assertIsNone(host.planner)
        self.assertIs(host.local,self.host_save)
        self.assertEqual(Save(host.local.path).digest,self.host_save.digest)

    def test_wrong_load_stale_load_and_overwrite_never_ready(self):
        self.host.prepare()
        self.pipe(self.host,self.guest)
        self.pipe(self.guest,self.host)
        for offset,path in [(50,self.host_save.path),(110,self.guest_save.path)]:
            self.host.read_game.return_value=GameState(False,('Host',path),140,offset,self.session)
            self.host.check_reload()
            self.assertTrue(self.host.net.out.empty())
        state=active(self.host_save,self.out)
        backup=state.parent/'backups'/(self.host_save.digest+'.sav')
        self.host_save.path.write_bytes(backup.read_bytes())
        self.load_host()
        self.assertEqual(self.pipe(self.host,self.guest)['kind'],'sync_error')
        self.assertTrue(self.host.net.out.empty())
        self.assertIn('combined army',self.host.error)
        self.host.transfer.start.assert_not_called()

    def test_lobby_overwrite_with_original_army_revokes_ready(self):
        self.prepare()
        state=active(self.host_save,self.out)
        backup=state.parent/'backups'/(self.host_save.digest+'.sav')
        self.host_save.path.write_bytes(backup.read_bytes())
        self.host.check_prepared(state)
        self.assertEqual(self.pipe(self.host,self.guest)['kind'],'sync_error')
        for app in (self.host,self.guest):
            self.assertEqual(app.ready,'Prepared save changed')
            self.assertIn('combined army',app.error)

    def test_result_survives_missed_load_event_and_formatted_status(self):
        from zipfile import ZipFile
        host=self.host
        host.prepare()
        self.pipe(host,self.guest)
        self.pipe(self.guest,host)
        combined=Save(self.host_save.path)
        result=combined.write(self.folder,'Host',dict(combined.info,playedGames='1'),combined.army)
        with ZipFile(result) as source, ZipFile(combined.path,'w') as target:
            for key in source.namelist():
                data=source.read(key)
                if key=='status':
                    data=data.replace(b'{playedGames 1}',b'{playedGames\r\n\t1 }')
                target.writestr(key,data)
        state=active(host.local,self.out)
        self.assertIsNotNone(host.find_result(state))
        host.check_reload()
        self.assertIsNone(host.reload_pending)
        self.assertFalse(host.error)
        self.assertTrue(host.returned)
        self.pipe(host,self.guest)
        self.assertNotIn('invite',self.guest.ready.lower())
        host.transfer.start.assert_not_called()
        host.transfer.active=None
        host.advance_return(host.detected+4)
        self.assertEqual(self.pipe(host,self.guest)['kind'],'result')
        self.pipe(self.guest,host)
        self.assertIsNone(host.waiting)
        self.assertEqual(self.guest.local.info['playedGames'],'1')

    def test_reconnect_does_not_bypass_reload(self):
        self.host.prepare()
        self.pipe(self.host,self.guest)
        self.pipe(self.guest,self.host)
        for peer in (self.host,self.guest):
            peer.event(dict(kind='lost',reason='test'))
        self.connect()
        self.guest.auto_sync(1)
        self.guest.auto_sync(3)
        self.pipe(self.guest,self.host)
        self.assertEqual(self.pipe(self.host,self.guest)['kind'],'synced')
        self.load_host()
        self.assertEqual(self.pipe(self.host,self.guest)['kind'],'ready')
        self.assertEqual(self.host.round_id,self.guest.round_id)

    def finish(self):
        self.prepare()
        combined=Save(self.host_save.path)
        self.assertEqual([combined.info[k] for k in RESOURCES],['166.125','693','6.5','2'])
        result=dict(combined.info,playedGames='1',mp='176.75',ap='696',rp='7',sp='4')
        saved=combined.write(self.folder,'Host',result,combined.army)
        saved.replace(self.host_save.path)
        self.host.returned=m.pending(self.root)
        self.host.recover()
        return self.pipe(self.host,self.guest)

    def test_share_once_and_split_only_the_rewards(self):
        self.finish()
        self.pipe(self.guest,self.host)
        h,g=self.host.local,self.guest.local
        self.assertEqual([h.info[k] for k in RESOURCES],['102','352','5','2'])
        self.assertEqual([g.info[k] for k in RESOURCES],['76.125','345','3.5','2'])
        self.assertIsNone(initial_grant(h,self.out))
        # Spend from P1 only, then award 1 MP. No second split of either balance.
        h.info['mp']='70.875'
        joint=join(h,g,self.out,grant=initial_grant(h,self.out))
        battle=Save(joint)
        battle.info.update(playedGames='2',mp='148')
        a,b=map(Save,split(battle,joint.with_name('commanders.json'),self.out,[]))
        self.assertEqual((a.info['mp'],b.info['mp']),('71.875','77.125'))
        for k in ('ap','rp','sp'):
            self.assertEqual(Decimal(a.info[k])+Decimal(b.info[k]),Decimal(battle.info[k]))

    def extra_guest_mod(self):
        self.enterContext(patch.object(m,'HOME',self.root))
        self.guest.profile=Mock()
        self.guest.profile.get.return_value='1'
        self.guest.art_root=self.root/'common/Game'
        options=self.root/'profiles/1/options.set'
        options.parent.mkdir(parents=True)
        options.write_text('{mods "JointCommand:0"}')
        return options

    def test_next_round_mod_warning_allows_edit_and_holds_ready_until_corrected(self):
        from army_builder import Builder
        host,guest=self.host,self.guest
        self.finish()
        options=self.extra_guest_mod()
        self.assertEqual(self.pipe(guest,host)['kind'],'received')
        self.assertEqual(self.pipe(host,guest)['kind'],'army')
        self.assertIn('disable only JointCommand',guest.mod_warning)
        self.assertEqual(m.peer_card.status(guest),'Check GoH mods')
        self.assertEqual(guest.local.info['playedGames'],'1')
        self.assertEqual(guest.report.number,1)
        before=guest.local.digest
        rules=dict(guest.rules,ammo={},factions={key:dict(side,tech={},skipped=[])
                                                for key,side in guest.rules['factions'].items()})
        editor=Mock(testing=False,saved_version=0,rules_id=guest.rules_id,model=Builder(guest.local,rules))
        with patch.object(m,'Planner',return_value=editor):
            guest.open_planner()
        self.assertEqual(self.pipe(guest,host)['kind'],'editing')
        scout=next(i for i,row in enumerate(editor.model.army.rows) if row[0]=='scout')
        editor.model.move(scout,0)
        guest.finish_planning(editor,True)
        revised=Save(self.guest_save.path)
        self.assertNotEqual(revised.digest,before)
        self.assertEqual(revised.army.rows[scout][1],0)
        self.assertEqual(guest.ready_digest,revised.digest)
        self.assertFalse(guest.sent)
        guest.auto_sync(10)
        self.assertTrue(guest.net.out.empty())
        self.assertIsNone(host.other)
        options.write_text('{mods}')
        guest.auto_sync(13)
        self.assertFalse(guest.mod_warning)
        self.assertTrue(guest.sent)
        self.assertEqual(self.pipe(guest,host)['revision'],revised.digest)
        self.assertEqual(self.pipe(host,guest)['kind'],'synced')
        self.assertEqual(m.peer_card.status(guest),'Ready')
        guest.auto_sync(17)
        self.assertTrue(guest.net.out.empty())

    def test_recovery_delivers_pending_result_despite_changed_guest_mod_selection(self):
        self.finish()
        # Recreate a disconnect just before applying the result on the guest.
        original=self.out/'Client backups'/(self.guest_save.digest+'.sav')
        self.guest_save.path.write_bytes(original.read_bytes())
        self.host=self.peer('host',Save(self.host_save.path))
        self.guest=self.peer('guest',None)
        self.extra_guest_mod()
        self.connect()
        self.guest.auto_sync(1)
        self.guest.auto_sync(3)
        self.assertEqual(self.pipe(self.guest,self.host)['kind'],'army')
        self.assertEqual(self.pipe(self.host,self.guest)['kind'],'synced')
        self.assertEqual(self.pipe(self.host,self.guest)['kind'],'result')
        self.assertEqual(self.pipe(self.guest,self.host)['kind'],'received')
        self.assertIsNone(self.host.waiting)
        self.assertEqual(self.pipe(self.host,self.guest)['kind'],'army')
        self.assertEqual(self.guest.local.info['playedGames'],'1')
        self.assertEqual(self.guest.local.info['mp'],'76.125')
        self.assertIn('disable only JointCommand',self.guest.mod_warning)
        self.assertFalse(self.guest.sent)
        self.assertTrue(self.guest.net.out.empty())

    def test_two_consecutive_rounds_over_local_connection(self):
        # Exercise the manager with the real session, saves and delivery receipts.
        # Only the game load and battle result are simulated.
        self.enterContext(patch('session.local_profile',return_value=dict(kind='profile',name='Test')))
        host=self.peer('host',self.host_save)
        guest=self.peer('guest',None)
        for peer in (host,guest):
            peer.net=m.Session()
            self.addCleanup(peer.net.close)
        def receive(peer,kind):
            packet=peer.net.events.get(timeout=5)
            self.assertEqual(packet['kind'],kind,packet.get('reason'))
            peer.event(packet)
        guest.net.join(host.net.host('127.0.0.1'))
        receive(host,'connected')
        receive(guest,'connected')
        for day in (1,2):
            # The guest can edit immediately, even if the host's editor
            # has already paused the save watcher after the last report.
            receive(guest,'army')
            self.assertEqual(guest.other.info['playedGames'],str(day-1))
            guest.publish()
            receive(host,'army')
            receive(guest,'synced')
            host.read_game=Mock(return_value=GameState(True,None,100,-1,self.session))
            host.prepare()
            receive(guest,'prepare')
            receive(host,'accepted')
            host.read_game.return_value=GameState(False,('Host',host.local.path),140,100,self.session)
            host.check_reload()
            receive(guest,'ready')
            combined=Save(host.local.path)
            result=dict(combined.info,playedGames=str(day),mp=str(Decimal(combined.info['mp'])+10))
            combined.files['point_1_2']=bytes([day])
            combined.write(self.folder,'Host',result,combined.army).replace(host.local.path)
            host.returned=host.find_result(active(host.local,self.out))
            host.recover()
            receive(guest,'result')
            receive(host,'received')
            self.assertIsNone(host.waiting)
            for peer,side,base in ((host,'usa','96'),(guest,'eng','70.125')):
                saved=Save(peer.local.path)
                self.assertEqual(saved.info['army'],side)
                self.assertEqual(saved.info['playedGames'],str(day))
                self.assertEqual(Decimal(saved.info['mp']),Decimal(base)+5*day)
                self.assertEqual(saved.files['point_1_2'],bytes([day]))

    def end_native(self,army=None):
        import json
        self.host.native_enabled=True
        self.prepare()
        combined=Save(self.host_save.path)
        state=active(self.host.local,self.out)
        meta=json.loads(state.read_text())
        result=dict(combined.info,playedGames='1',mp='176.75',ap='696',rp='7',sp='4')
        rows=army(combined.army) if army else combined.army
        combined.write(self.folder,'Host',result,rows).replace(self.host_save.path)
        self.host.returned=m.pending(self.root,state)
        self.host.detected=10
        req=Mock(round_id=self.host.round_id,returning=False,registration=meta['native'])
        req.observations.return_value=bytes(65536)
        self.host.transfer.active=req
        return req,state

    def test_return_waits_for_stable_result_and_correct_menu(self):
        req,state=self.end_native()
        host=self.host
        with patch.object(m,'game_windows',return_value=[(1,64)]):
            host.advance_return(12)
            req.finish.assert_not_called()
            saved=host.returned[0]
            host.advance_return(14)
            req.finish.assert_called_once_with(saved)
            self.assertTrue(state.with_name('control.json').exists())
            req.returning=True
            host.read_game.return_value=GameState(True,None,200,-1,(33,17,'invalid'))
            host.advance_return(15)
            with self.assertRaisesRegex(ValueError,'main menu'):
                host.recover()
            self.assertFalse(state.with_name('returned.txt').exists())
            self.assertEqual(Save(host.local.path).digest,saved.digest)
            host.read_game.return_value=GameState(True,None,220,-1,self.session)
            host.advance_return(16)
            host.advance_return(17)
            req.finish.assert_called_once()
        self.assertTrue(state.with_name('returned.txt').exists())
        self.pipe(host,self.guest)
        self.assertTrue(host.net.out.empty())
        self.pipe(self.guest,host)
        self.assertEqual(self.pipe(host,self.guest)['kind'],'army')
        self.assertEqual(self.guest.other.info['playedGames'],host.local.info['playedGames'])
        # The regular save watcher must not send it again and reset an editor.
        host.auto_sync(20)
        host.auto_sync(23)
        for player in host,self.guest:
            self.assertEqual(player.report.gains,dict(mp='6',ap='2',rp='1',sp='1'))
            self.assertEqual(player.balances['mp'],player.local.info['mp'])
            self.assertFalse(player.round_id)
        self.assertTrue(host.net.out.empty())

    def test_changed_result_never_requests_menu_or_commits(self):
        req,state=self.end_native()
        battle=self.host.returned[0]
        battle.write(self.folder,'Host',dict(battle.info,mp='800'),battle.army).replace(battle.path)
        self.host.advance_return(14)
        req.finish.assert_not_called()
        self.assertIsNone(self.host.returned)
        self.assertFalse(state.with_name('returned.txt').exists())

    def test_offline_victory_commits_both_saves_then_delivers_on_reconnect(self):
        req,state=self.end_native()
        h=self.host
        req.returning=False
        req.last=(8,'Ally changed or unmatched - use manual transfer')
        h.net.connected=False
        h.event(dict(kind='lost',reason='Left the game'))
        h.returned=h.detected=None
        h.last_check=0
        h.poll_results(20)
        self.assertIsNotNone(h.returned)
        h.poll_results(h.detected+4)
        self.assertIsNotNone(h.waiting)
        self.assertTrue(h.net.out.empty())
        self.assertEqual(h.local.info['playedGames'],'1')
        self.assertEqual(h.report.gains,dict(mp='6',ap='2',rp='1',sp='1'))
        self.assertEqual(Save(h.waiting).info['mp'],'76.125')
        self.assertFalse(state.with_name('delivered').exists())
        # A restart should restore the reward preview, not pre-battle balances.
        self.host=self.peer('host',Save(h.local.path))
        self.guest=self.peer('guest',None)
        self.connect()
        self.assertEqual(self.host.balances['mp'],h.local.info['mp'])
        self.assertEqual(self.host.report.gains,h.report.gains)
        self.guest.auto_sync(1)
        self.guest.auto_sync(3)
        self.pipe(self.guest,self.host)
        self.pipe(self.host,self.guest)
        self.pipe(self.host,self.guest)
        self.pipe(self.guest,self.host)
        self.assertEqual(self.guest.local.info['mp'],'76.125')
        self.assertTrue(state.with_name('delivered').exists())

    def test_receipt_retry_is_automatic_and_does_not_repeat_the_reward(self):
        packet=self.finish()
        before=self.guest.local.digest
        self.guest.net.out.get_nowait()  # Simulate a dropped receipt.
        self.host.poll_results(self.host.next_delivery-1)
        self.assertTrue(self.host.net.out.empty())
        self.host.poll_results(self.host.next_delivery+1)
        self.assertEqual(self.pipe(self.host,self.guest),packet)
        self.assertEqual(self.guest.local.digest,before)
        self.pipe(self.guest,self.host)
        self.assertIsNone(self.host.waiting)

    def test_new_seed_between_polls_keeps_home_request_and_prompts_after_sync(self):
        host,guest=self.host,self.guest
        host.native_enabled=True
        self.prepare()
        state=active(host.local,self.out)
        combined=Save(host.local.path)
        self.assertIsNone(host.find_result(state))
        info=dict(combined.info,seed='3819277253',playedGames='1',mp='176.75')
        combined.write(self.folder,'Host',info,combined.army).replace(host.local.path)
        host.error='Wrong result or campaign'
        req=Mock(round_id=host.round_id,registration='',returning=False,done=False)
        host.transfer.active=req
        host.check_prepared(state)
        self.assertTrue(host.returned)
        self.assertFalse(host.error)
        now=host.detected
        with patch.object(m,'game_windows',return_value=[(1,64)]):
            host.advance_return(now+4)
            req.finish.assert_called_once_with(host.returned[0])
            req.returning=req.done=True
            host.read_game.return_value=GameState(True,None,200,-1,self.session)
            host.advance_return(now+5)
        with patch.object(m.return_prompt,'show') as show:
            host.maybe_return_prompt()
            self.pipe(host,guest)
            guest.maybe_return_prompt()
            show.assert_not_called()
            self.pipe(guest,host)
            host.maybe_return_prompt()
            host.maybe_return_prompt()
            show.assert_called_once_with(host)
            self.pipe(host,guest)
            guest.maybe_return_prompt()
            guest.maybe_return_prompt()
            self.assertEqual(show.call_count,2)
            show.assert_called_with(guest)
        for player in (host,guest):
            self.assertEqual(player.local.info['seed'],'15')
            self.assertEqual(player.local.info['playedGames'],'1')

    def test_stale_sandbox_export_does_not_finish_or_commit(self):
        req,state=self.end_native()
        old=Save(self.guest_save.path)
        self.host.game_result=lambda _:old
        old.path.write_bytes(b'new export being written')
        self.host.advance_return(14)
        req.finish.assert_not_called()
        self.assertIsNone(self.host.returned)
        self.assertFalse(state.with_name('returned.txt').exists())

    def test_review_later_only_for_indistinguishable_original_infantry(self):
        def lost_marker(army):
            army.parts=[p for p in army.parts if not ('jc_n' in p and '_2_1"' in p)]
            return army
        req,state=self.end_native(lost_marker)
        req.observations.return_value=b''
        with patch.object(m.debrief_view,'choose',side_effect=[None,[1]]) as dialog:
            self.host.advance_return(14)
            self.host.advance_return(15)
            self.assertEqual(dialog.call_count,1)
            self.assertTrue(self.host.returned)
            self.assertFalse(self.host.detected)
            self.assertFalse(state.with_name('returned.txt').exists())
            self.host.recover()
            self.assertEqual(dialog.call_count,2)
        self.pipe(self.host,self.guest)
        self.pipe(self.guest,self.host)
        for app in self.host,self.guest:
            self.assertEqual(sum(row[0]=='scout' for row in app.local.army.rows),1)

    def test_unknown_equipment_goes_to_host_without_prompt(self):
        from test_debrief import trophy
        self.end_native(lambda army:army.combine(trophy()))
        with patch.object(m.debrief_view,'choose') as dialog:
            self.host.advance_return(14)
            dialog.assert_not_called()
        self.pipe(self.host,self.guest)
        self.pipe(self.guest,self.host)
        self.assertIn('t3476_40',self.host.local.army.text())
        self.assertNotIn('t3476_40',self.guest.local.army.text())
        self.assertIn('boots',self.host.local.army.text())
        self.assertIn(('t3476_40','+1 in reserve'),self.host.report.changes)
        self.assertEqual(self.host.report.captures,(('t3476_40',1),))
        self.assertEqual(self.guest.report.captures,())

    def test_verified_trophy_returns_without_prompt(self):
        from test_debrief import trophy
        req,state=self.end_native(lambda army:army.combine(trophy()))
        ledger=bytearray(65536)
        ledger[811]=ledger[812]=2
        req.observations.return_value=ledger
        with patch.object(m.debrief_view,'choose') as dialog:
            self.host.advance_return(14)
            dialog.assert_not_called()
        self.pipe(self.host,self.guest)
        self.assertIn('t3476_40',self.guest.local.army.text())
        self.assertNotIn('t3476_40',self.host.local.army.text())
        self.assertEqual(self.host.report.captures,())
        self.assertEqual(self.guest.report.captures,(('t3476_40',1),))

    def test_both_armies_wiped_out_can_rebuild(self):
        from conquest import Army
        self.end_native(lambda _:Army())
        self.host.advance_return(14)
        self.pipe(self.host,self.guest)
        self.pipe(self.guest,self.host)
        self.assertFalse(any(stage==1 for _,stage,_ in self.host.local.army.rows))
        self.host.auto_sync(20)
        self.host.auto_sync(23)
        self.pipe(self.host,self.guest)
        self.assertTrue(self.guest.other)
        self.assertFalse(self.guest.sent)
        self.assertIsNone(self.guest.grant)
        self.assertTrue(any('lost' in text for _,text in self.guest.report.changes))

    def test_preparation_keeps_stock_game_settings(self):
        self.prepare()
        combined=Save(self.host_save.path)
        self.assertNotIn('mods',combined.info)
        self.assertEqual(combined.files,self.host_save.files)
        self.assertFalse(hasattr(m.Manager,'capacity'))

    def test_undo_and_reconnect_do_not_reset_the_draft(self):
        self.prepare()
        self.host.read_game.return_value=GameState(True,None,170,-1,self.session)
        self.host.undo()
        self.pipe(self.host,self.guest)
        self.pipe(self.host,self.guest)
        self.assertEqual(self.host.local.info['mp'],'190.25')
        self.assertEqual(self.guest.local.info['mp'],'70.125')
        self.assertIsNone(self.guest.reset_digest)
        self.host.local.info['mp']='150'
        self.assertEqual(initial_grant(self.host.local,self.out),self.grant)

    def test_receipt_survives_restart_and_missing_last_ack(self):
        packet=self.finish()
        applied=self.guest.local.digest
        self.assertTrue(receipt_path(self.guest.local,self.out).exists())
        first=self.guest.net.out.get_nowait()
        self.guest.event(packet)
        self.assertEqual(first,self.guest.net.out.get_nowait())
        self.host.event(dict(first,battle='Joint stale'))
        self.host.event(dict(first,result_id='wrong'))
        self.assertTrue(self.host.waiting)
        self.host=self.peer('host',Save(self.host_save.path))
        self.guest=self.peer('guest',None)
        self.connect()
        self.assertEqual(self.pipe(self.guest,self.host),first)
        self.assertIsNone(self.host.waiting)
        self.assertEqual(Save(self.guest_save.path).digest,applied)
        self.assertTrue(self.host.record.with_name('delivered').exists())

    def test_restart_before_result_retries_the_original_roster(self):
        self.finish()
        # Simulate a crash just before the guest slot was replaced.
        original=self.out/'Client backups'/(self.guest_save.digest+'.sav')
        self.guest_save.path.write_bytes(original.read_bytes())
        self.host=self.peer('host',Save(self.host_save.path))
        self.guest=self.peer('guest',None)
        self.connect()
        self.assertTrue(self.guest.net.out.empty())
        self.guest.auto_sync(1)
        self.guest.auto_sync(3)
        self.pipe(self.guest,self.host)
        self.pipe(self.host,self.guest)
        self.pipe(self.host,self.guest)
        self.pipe(self.guest,self.host)
        self.assertEqual(self.guest.local.info['playedGames'],'1')
        self.assertIsNone(self.host.waiting)

    def test_mod_change_after_ready_stops_prepare_before_swap(self):
        host,guest=self.host,self.guest
        host.prepare()
        with patch.object(guest,'check_game_mods',side_effect=m.ModMismatch('Apply the correct order.')):
            self.pipe(host,guest)
        self.assertFalse(guest.sent)
        self.assertTrue(guest.mod_warning)
        self.assertEqual(self.pipe(guest,host)['kind'],'declined')
        self.assertIsNone(host.preparing)
        self.assertIsNone(active(host.local,self.out))
        self.assertEqual(Save(self.host_save.path).digest,self.host_save.digest)

    def test_edit_crossing_prepare_aborts_before_host_swap(self):
        self.host.prepare()
        with patch.object(m,'Planner',return_value=Mock()):
            self.guest.open_planner()
        self.pipe(self.host,self.guest)
        self.pipe(self.guest,self.host)
        self.pipe(self.guest,self.host)
        self.assertIsNone(self.host.preparing)
        self.assertIsNone(self.host.other)
        self.assertIsNone(active(self.host.local,self.out))
        self.assertEqual(Save(self.host_save.path).digest,self.host_save.digest)

    def test_accepted_roster_locked_until_ready_and_wrong_result_refused(self):
        self.host.prepare()
        self.pipe(self.host,self.guest)
        with self.assertRaisesRegex(ValueError,'battle'):
            self.guest.open_planner()
        self.pipe(self.guest,self.host)
        self.load_host()
        self.pipe(self.host,self.guest)
        with self.assertRaisesRegex(ValueError,'roster'):
            self.guest.event(dict(kind='result',battle=self.host.round_id,revision='another'))
        self.assertEqual(Save(self.guest_save.path).digest,self.guest_save.digest)

    def test_discard_after_conflict_keeps_disk_save_and_respects_cancel(self):
        changed=copy(self.guest_save)
        changed.info=dict(changed.info,mp='60')
        latest=replace(self.guest_save,changed,self.out/'Client backups')
        editor=Mock(testing=False,saved_version=0,rules_id=self.guest.rules_id)
        editor.model.version=1
        editor.model.local=self.guest_save
        editor.model.save.side_effect=ValueError('Campaign changed.')
        self.guest.planner=editor
        with patch.object(m.messagebox,'askyesno',side_effect=[False,True]):
            self.guest.finish_planning(editor,False)
            editor.destroy.assert_not_called()
            self.guest.finish_planning(editor,False)
        editor.destroy.assert_called_once()
        self.assertIsNone(self.guest.planner)
        self.assertEqual(self.guest.local.digest,latest.digest)
        self.assertEqual(Save(self.guest_save.path).digest,latest.digest)
