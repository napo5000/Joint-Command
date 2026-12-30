from contextlib import contextmanager
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from conquest import Save, join, split
from client import host_budget, initial_grant, save_host_budget
import slots
import test_conquest


class SlotTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(prefix='joint-command-slots-')
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.out=self.root/'out'
        fixture=test_conquest.TestCommand()
        fixture.root=self.root
        host=fixture.fixture('usa',7)
        self.guest=fixture.fixture('eng',2)
        self.host=Save(host.write(self.root,'Home',host.info,host.army))
        self.joint=join(self.host,self.guest,self.out)
        self.state=self.joint.with_name('commanders.json')
        self.journal=self.state.with_name('slot-change.json')
        self.receipt=self.state.with_name('returned.txt')

    @contextmanager
    def interrupt(self,after=True):
        """Fail immediately before or after the real atomic slot replacement."""
        swap=os.replace
        def fail(source,target):
            if target!=self.host.path:
                return swap(source,target)
            self.assertTrue(self.journal.exists())
            if after:
                swap(source,target)
            raise InterruptedError('simulated interruption')
        with patch.object(slots.os,'replace',fail), self.assertRaises(InterruptedError):
            yield

    def battle(self):
        prepared=slots.prepare_slot(self.host,self.joint)
        saved=prepared.write(self.out,'Home',dict(prepared.info,playedGames='1'),prepared.army)
        saved.replace(self.host.path)
        battle=Save(self.host.path)
        return battle,split(battle,self.state,self.out,[])

    def test_same_filename_new_seed_is_not_prepared(self):
        fresh=slots.prepare_slot(self.host,self.joint)
        fresh.info['seed']='new-seed'
        self.assertIsNone(slots.active(fresh,self.out))

    def test_lobby_seed_and_normalized_army_keep_identity(self):
        prepared=slots.prepare_slot(self.host,self.joint)
        rewritten=prepared.write(self.out,'Home',dict(prepared.info,seed='3123456'),prepared.army)
        rewritten.replace(self.host.path)
        lobby=Save(self.host.path)
        self.assertTrue(slots.verify_prepared(lobby,self.state))
        self.assertEqual(slots.active(lobby,self.out),self.state)
        with self.assertRaisesRegex(ValueError,'undo'):
            slots.restore(lobby,self.state)
        result=Save(lobby.write(self.out,'Home',dict(lobby.info,playedGames='1'),lobby.army))
        returned=split(result,self.state,self.out,[])
        self.assertEqual([Save(p).info['seed'] for p in returned],[self.host.info['seed']]*2)

    def test_lobby_rejects_swapped_breed_and_missing_roster(self):
        prepared=slots.prepare_slot(self.host,self.joint)
        prepared.army.parts=[p.replace('"crew"','"stranger"') for p in prepared.army.parts]
        prepared.write(self.out,'Home',dict(prepared.info,seed='1245'),prepared.army).replace(self.host.path)
        self.assertFalse(slots.verify_prepared(Save(self.host.path),self.state))

    def test_lobby_rolls_risk_and_reward_then_all_squads_are_lost(self):
        from conquest import Army
        prepared=slots.prepare_slot(self.host,self.joint)
        info=dict(prepared.info,seed='3819277253',
                  mapPoints='{\r\n{risk high}\r\n{reward ammo}\r\n{name test}\r\n}')
        prepared.write(self.out,'Home',info,prepared.army).replace(self.host.path)
        lobby=Save(self.host.path)
        self.assertTrue(slots.verify_prepared(lobby,self.state))
        lobby.write(self.out,'Home',dict(info,playedGames='1'),Army()).replace(self.host.path)
        returned=split(Save(self.host.path),self.state,self.out,[])
        self.assertEqual([Save(p).info['seed'] for p in returned],[self.host.info['seed']]*2)

    def test_reopened_lobby_keeps_verified_seed_for_result_without_peer(self):
        prepared=slots.prepare_slot(self.host,self.joint)
        prepared.write(self.out,'Home',dict(prepared.info,seed='48312'),prepared.army).replace(self.host.path)
        lobby=Save(self.host.path)
        self.assertEqual(slots.active(lobby,self.out),self.state)
        lobby.write(self.out,'Home',dict(lobby.info,playedGames='1'),lobby.army).replace(self.host.path)
        result=Save(self.host.path)
        self.assertEqual(slots.active(result,self.out),self.state)
        paths=split(result,self.state,self.out,[])
        self.assertTrue(all(Save(p).info['seed']==self.host.info['seed'] for p in paths))

    def test_continue_accepts_verified_lobby_and_result_but_rejects_name_collision(self):
        from save_browser import SaveBrowser
        target=self.root/'profiles'/'123'/'campaign'/'home.sav'
        prepared=slots.publish_new(self.host,self.joint,target)
        view=SaveBrowser()
        view.home,view.out,view.profile=self.root,self.out,'123'
        view.saves,view.first=[self.host.path],0
        for games in ('0','1'):
            info=dict(prepared.info,seed='48312',playedGames=games)
            prepared.write(self.out,'Home',info,prepared.army).replace(target)
            view.select_save(0)
            self.assertTrue(view.info_rows,view.notice)
            self.assertEqual(dict(view.info_rows)['Day of conflict'],str(int(games)+1))
        self.host.write(self.out,'Home',dict(self.host.info,seed='777'),self.host.army).replace(target)
        view.select_save(0)
        self.assertFalse(view.info_rows)
        self.assertIn('different GOH campaign',view.notice)

    def test_retry_first_publish_after_crash_before_link(self):
        target=self.root/'profiles'/'123'/'campaign'/'home.sav'
        # Stop after the journal hits disk, without running the normal error handler.
        with patch.object(slots.os,'link',side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            slots.publish_new(self.host,self.joint,target)
        self.assertFalse(target.exists())
        self.assertTrue(self.journal.exists())
        self.guest.info['mp']='25'
        second=join(self.host,self.guest,self.out)
        prepared=slots.publish_new(self.host,second,target)
        self.assertEqual(slots.active(prepared,self.out),second.with_name('commanders.json'))
        self.assertFalse(self.journal.exists())

    def test_interrupted_return_preserves_original_guest_result(self):
        battle,paths=self.battle()
        with self.interrupt():
            slots.complete_return(battle,self.state,paths)
        recovered=Save(self.host.path)
        self.assertEqual(recovered.army.text(),Save(paths[0]).army.text())
        self.assertFalse(self.receipt.exists())
        self.assertIsNone(slots.active(recovered,self.out))
        self.assertEqual(Path(self.receipt.read_text(encoding='utf8')),paths[1])
        self.assertIn('eng_tank',[unit for unit,_,_ in Save(paths[1]).army.rows])
        self.assertFalse(self.journal.exists())
        slots.reconcile(recovered,self.out)
        self.assertEqual(recovered.digest,slots.fingerprint(self.host.path))
        with self.assertRaisesRegex(ValueError,'no longer'):
            slots.complete_return(recovered,self.state,paths)

    def test_interrupted_before_swap_is_retryable(self):
        battle,paths=self.battle()
        with self.interrupt(after=False):
            slots.complete_return(battle,self.state,paths)
        self.assertEqual(slots.active(battle,self.out),self.state)
        self.assertEqual(slots.fingerprint(self.host.path),battle.digest)
        self.assertFalse(self.receipt.exists())
        slots.complete_return(battle,self.state,paths)
        self.assertTrue(self.receipt.exists())

    def test_unrecognized_slot_is_not_overwritten_or_split_again(self):
        battle,paths=self.battle()
        with self.interrupt():
            slots.complete_return(battle,self.state,paths)
        changed=self.host.write(self.out,'Newer',dict(self.host.info,mp='555'),self.host.army)
        changed.replace(self.host.path)
        current=Save(self.host.path)
        with self.assertRaisesRegex(ValueError,'interrupted update'):
            slots.active(current,self.out)
        self.assertTrue(self.journal.exists())
        self.assertFalse(self.receipt.exists())
        self.assertEqual(current.digest,slots.fingerprint(self.host.path))

    def test_interrupted_return_rejects_changed_guest_result(self):
        battle,paths=self.battle()
        with self.interrupt():
            slots.complete_return(battle,self.state,paths)
        paths[1].write_bytes(paths[0].read_bytes())
        with self.assertRaisesRegex(ValueError,'Ally result changed'):
            slots.reconcile(Save(self.host.path),self.out)
        self.assertFalse(self.receipt.exists())
        self.assertTrue(self.journal.exists())

    def test_interrupted_prepare_and_undo(self):
        with self.interrupt():
            slots.prepare_slot(self.host,self.joint)
        prepared=Save(self.host.path)
        self.assertEqual(slots.active(prepared,self.out),self.state)
        self.assertEqual(self.state.with_name('active').read_text(),prepared.digest)
        with self.interrupt():
            slots.restore(prepared,self.state)
        restored=Save(self.host.path)
        self.assertIsNone(slots.active(restored,self.out))
        self.assertEqual(restored.army.text(),self.host.army.text())
        self.assertTrue(self.state.with_name('cancelled').exists())

    def test_undo_restores_exact_source_and_draft_after_interruption(self):
        grant=initial_grant(self.host,self.out)
        draft=host_budget(self.host,grant,self.out)
        draft.info['mp']='19.75'
        draft.army=draft.army.subset([1,None,2,6])
        save_host_budget(draft,grant,self.out)
        prepared=slots.prepare_slot(self.host,self.joint)
        # A real undo normally happens later than the original timestamp.
        with patch('conquest.time.time',return_value=2000000000), self.interrupt():
            slots.restore(prepared,self.state)
        recovered=Save(self.host.path)
        self.assertIsNone(slots.active(recovered,self.out))
        self.assertEqual(recovered.digest,self.host.digest)
        reopened=host_budget(recovered,grant,self.out)
        self.assertEqual(reopened.info['mp'],'19.75')
        self.assertEqual(reopened.army.text(),draft.army.text())

    def test_undo_first_publication_preserves_the_managed_draft(self):
        source=self.out/'Campaigns'/'123'
        target=self.root/'profiles'/'123'/'campaign'/'home.sav'
        source.mkdir(parents=True)
        staged=Save(self.host.write(source,'Home',self.host.info,self.host.army))
        grant=initial_grant(staged,self.out)
        draft=host_budget(staged,grant,self.out)
        draft.info['mp']='17.25'
        save_host_budget(draft,grant,self.out)
        prepared=slots.publish_new(staged,self.joint,target)
        restored=slots.restore(prepared,self.state)
        reopened=host_budget(restored,grant,self.out)
        self.assertEqual(reopened.info['mp'],'17.25')
        reopened.info['mp']='11.25'
        save_host_budget(reopened,grant,self.out)
        self.assertEqual(host_budget(restored,grant,self.out).info['mp'],'11.25')
        # A different profile using a copy of the same source cannot inherit the draft.
        target2=self.root/'profiles'/'456'/'campaign'/'home.sav'
        target2.parent.mkdir(parents=True)
        target2.write_bytes(staged.path.read_bytes())
        self.assertNotEqual(host_budget(Save(target2),grant,self.out).info['mp'],'17.25')

    def test_undo_refuses_game_save_after_active_check(self):
        prepared=slots.prepare_slot(self.host,self.joint)
        newer=prepared.write(self.out,'Home',dict(prepared.info,playedGames='1'),prepared.army)
        digest=slots.fingerprint(newer)
        read=Path.read_text
        def game_save(path,*args,**kwargs):
            text=read(path,*args,**kwargs)
            if path==self.state.with_name('active'):
                newer.replace(self.host.path)
            return text
        with patch.object(Path,'read_text',game_save), self.assertRaisesRegex(ValueError,'changed'):
            slots.restore(self.host,self.state)
        self.assertEqual(slots.fingerprint(self.host.path),digest)
        self.assertEqual(slots.active(prepared,self.out),self.state)

    def test_existing_slot_requires_connection_at_replacement(self):
        with self.assertRaisesRegex(ValueError,'disconnected'):
            slots.prepare_slot(self.host,self.joint,connected=lambda:False)
        self.assertEqual(slots.fingerprint(self.host.path),self.host.digest)
        self.assertFalse(self.journal.exists())
        self.assertFalse(self.state.with_name('active').exists())

    def test_guard_cannot_overwrite_a_newer_campaign(self):
        newer=self.host.write(self.out,'Home',dict(self.host.info,mp='123.25'),self.host.army)
        digest=slots.fingerprint(newer)
        with self.assertRaisesRegex(ValueError,'game just saved'):
            slots.prepare_slot(self.host,self.joint,guard=lambda:newer.replace(self.host.path))
        self.assertEqual(slots.fingerprint(self.host.path),digest)
        self.assertFalse(self.journal.exists())
        self.assertFalse(self.state.with_name('active').exists())

    def test_last_check_follows_before_commit_hook(self):
        changed=self.guest.path.read_bytes()
        def concurrent_save(digest):
            self.assertNotEqual(digest,self.host.digest)
            self.host.path.write_bytes(changed)
        with self.assertRaisesRegex(ValueError,'game just saved'):
            slots.replace(self.host,self.guest,self.out/'backups',before_commit=concurrent_save)
        self.assertEqual(self.host.path.read_bytes(),changed)
