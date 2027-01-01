"""GoH can write the profile's activation order when opening a co-op lobby."""
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from conquest import Save, join, join_party, split
from mod_stack import save_stack
import manager
import slots
import test_conquest


class LobbyModOrderTests(TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(TemporaryDirectory(prefix='jc-mod-order-')))
        self.out=self.home/'Joint Command'
        self.profile=self.home/'profiles'/'123'
        self.profile.mkdir(parents=True)
        self.options=self.profile/'options.set'
        self.target=self.profile/'campaign'/'home.sav'

    def prepare(self,active='"mod_77:0" "mod_88:0"',commanders=2,host_ap='700'):
        self.options.write_text('{options {mods '+active+'}}')
        self.canonical=save_stack(active)
        fixture=test_conquest.TestCommand()
        fixture.root=self.home
        host=fixture.fixture('usa',7)
        host.info['ap']=host_ap
        host.info['mods']=self.canonical
        guests=[fixture.fixture(side,2) for side in ('eng','fin','rus')[:commanders-1]]
        for guest in guests:
            guest.info['mods']=self.canonical
        self.host=Save(host.write(self.home,'Home',host.info,host.army))
        joint=join_party(self.host,guests,self.out,native=True,rules=None,grant=None,
                         revisions=[g.digest for g in guests])
        self.state=joint.with_name('commanders.json')
        self.prepared=slots.publish_new(self.host,joint,self.target)
        self.lobby_info=dict(self.prepared.info,seed='123456789',mods=active)

    def rewrite(self,**changes):
        info=dict(self.lobby_info,**changes)
        self.prepared.write(self.out,'Home',info,self.prepared.army).replace(self.target)
        return Save(self.target)

    def test_lobby_rounds_combined_ap_without_changing_personal_balances(self):
        self.prepare(host_ap='1391.55653')
        self.assertEqual(self.prepared.info['ap'],'1591.56')
        # Also replay an existing session prepared before normalization.
        meta=json.loads(self.state.read_bytes())
        meta['battle_start']['ap']='1591.55653'
        slots.atomic_json(self.state,meta)
        lobby=self.rewrite(ap='1591.56')
        self.assertTrue(slots.verify_prepared(lobby,self.state))
        snapshot=self.state.read_bytes()
        self.assertEqual(json.loads(snapshot)['lobby_start']['ap'],'1591.56')
        self.assertTrue(slots.verify_prepared(lobby,self.state))
        self.assertFalse(slots.verify_prepared(self.rewrite(ap='1591.45'),self.state))
        self.assertFalse(slots.verify_prepared(self.rewrite(ap='1591.67'),self.state))
        self.assertEqual(self.state.read_bytes(),snapshot)
        result=self.rewrite(ap='1841.56',playedGames='1')
        host,guest=map(Save,split(result,self.state,self.out,[]))
        self.assertEqual(Decimal(host.info['ap']),Decimal('1516.55653'))
        self.assertEqual(Decimal(guest.info['ap']),325)

    def test_rounded_down_ap_when_lobby_event_missed(self):
        self.prepare(host_ap='1391.55432')
        result=self.rewrite(ap='1591.55',playedGames='1')
        slots.confirm_result(result,self.state)
        host,guest=map(Save,split(result,self.state,self.out,[]))
        self.assertEqual(Decimal(host.info['ap']),Decimal('1391.55432'))
        self.assertEqual(Decimal(guest.info['ap']),200)
        with self.assertRaisesRegex(ValueError,'AP decreased'):
            split(self.rewrite(ap='1591.44',playedGames='1'),self.state,self.out,[])

    def test_drift_is_absolute_and_scoped_to_resources(self):
        self.prepare(host_ap='1391.55653')
        for field in ('mp','ap','rp','sp'):
            start=Decimal(self.prepared.info[field])
            for difference in ('-0.1','0.1','0.10001','-0.10001','-0.01'):
                changed=self.rewrite(**{field:str(start+Decimal(difference))})
                self.assertEqual(slots.verify_prepared(changed,self.state),
                                 abs(Decimal(difference))<=Decimal('0.1'))
        self.assertFalse(slots.verify_prepared(self.rewrite(ap='NaN'),self.state))
        self.assertFalse(slots.verify_prepared(self.rewrite(ap='1591.561',army='rus'),self.state))

    def test_drift_is_not_a_reward_or_a_deduction(self):
        self.prepare(host_ap='1391.55653')
        self.assertTrue(slots.verify_prepared(self.rewrite(ap='1591.65'),self.state))
        result=self.rewrite(ap='1591.65',playedGames='1')
        host,guest=map(Save,split(result,self.state,self.out,[]))
        self.assertEqual(Decimal(host.info['ap']),Decimal('1391.55653'))
        self.assertEqual(Decimal(guest.info['ap']),200)

    def test_lobby_retry_return_and_next_round_preserve_campaign_order(self):
        self.prepare()
        self.options.write_text('{options {mods "mod_77:12000" "mod_88:40400"}}')
        lobby=self.rewrite()
        self.assertNotEqual(lobby.info['mods'],self.canonical)
        self.assertTrue(slots.verify_prepared(lobby,self.state))
        verified=self.state.read_bytes()
        self.assertEqual(json.loads(verified)['lobby_seed'],lobby.info['seed'])
        self.assertTrue(slots.verify_prepared(Save(self.target),self.state))
        self.assertEqual(self.state.read_bytes(),verified)
        self.assertEqual(Save(self.target).digest,lobby.digest)

        result=self.rewrite(playedGames='1')
        slots.confirm_result(result,self.state)
        paths=split(result,self.state,self.out,[])
        host=slots.complete_return(result,self.state,paths)
        guest=Save(paths[1])
        for save in (host,guest):
            self.assertEqual(save.info['mods'],self.canonical)
            self.assertEqual(save.info['seed'],self.host.info['seed'])
        next_round=Save(join(host,guest,self.out,native=True))
        self.assertEqual(next_round.info['mods'],self.canonical)
        self.assertEqual(next_round.info['playedGames'],'1')

    def test_restart_recovers_result_even_if_lobby_rewrite_was_missed(self):
        self.prepare('"mod_77:0" "mod_88:0" "Balance Patch:0"',commanders=4)
        result=self.rewrite(playedGames='1')
        self.assertEqual(slots.active(result,self.out),self.state)
        self.assertEqual(json.loads(self.state.read_bytes())['lobby_seed'],result.info['seed'])
        paths=split(result,self.state,self.out,[])
        self.assertEqual(len(paths),4)
        for path in paths:
            self.assertEqual(Save(path).info['mods'],self.canonical)

    def test_continue_and_launch_use_the_prepared_order(self):
        self.prepare(commanders=3)
        lobby=self.rewrite()
        saved,state=slots.resolve_campaign(self.host,self.target,self.out)
        self.assertEqual(state,self.state)
        app=manager.Manager.__new__(manager.Manager)
        app.__dict__.update(local=saved,profile=Mock(get=lambda:'123'),art_root=self.home,
                            reload_pending=(state,None,None),net=Mock(connected=True,complete=True,seats={}),
                            native_enabled=True,automation=Mock(),round_id=state.parent.name,ally_name='Guest',
                            party_size=3,transfer=Mock(active=None),sandbox=False,render=Mock())
        with patch.object(manager,'HOME',self.home),patch.object(manager,'launch_game') as launch, \
                patch.object(manager.native_bridge,'Launch') as bridge:
            app.begin_launch('Home')
            self.assertEqual(bridge.call_args.args[0].digest,lobby.digest)
            self.options.write_text('{options {mods '+self.canonical+'}}')
            with self.assertRaisesRegex(ValueError,'GoH mods differ'):
                app.begin_launch('Home')
            launch.assert_called_once()

    def test_sandbox_validates_before_copying_result_to_temporary_folder(self):
        from ui_sandbox import export_test,live_copy
        self.prepare()
        exported=export_test(self.home,'123',self.prepared)
        name=exported.info['name'].strip('"')
        for day in ('0','1'):
            info=dict(self.lobby_info,playedGames=day)
            exported.write(self.out,name,info,exported.army).replace(exported.path)
            before=exported.path.read_bytes()
            result=live_copy(exported,self.state,self.prepared)
            self.assertEqual(exported.path.read_bytes(),before)
            self.assertEqual(result is None,day=='0')
        self.assertEqual(Save(self.target).info['mods'],self.canonical)

    def test_unconfirmed_reversal_and_actual_reorder_in_either_encoding_fail(self):
        self.prepare()
        self.options.unlink()
        self.assertFalse(slots.verify_prepared(self.rewrite(),self.state))
        self.options.write_text('{options {mods '+self.canonical+'}}')
        self.assertFalse(slots.verify_prepared(self.rewrite(mods=self.canonical),self.state))
        with self.assertRaisesRegex(ValueError,'Campaign mods changed'):
            slots.confirm_result(self.rewrite(mods=self.canonical,playedGames='1'),self.state)

    def test_partial_permutation_and_replaced_mod_fail_lobby_and_result(self):
        self.prepare('"mod_77:0" "mod_88:0" "Balance Patch:0"')
        before=self.state.read_bytes()
        for wrong in ('"mod_88:0" "mod_77:0" "Balance Patch:0"',
                      '"mod_77:0" "mod_99:0" "Balance Patch:0"'):
            with self.subTest(mods=wrong):
                self.assertFalse(slots.verify_prepared(self.rewrite(mods=wrong),self.state))
                with self.assertRaises(ValueError):
                    slots.confirm_result(self.rewrite(mods=wrong,playedGames='1'),self.state)
                self.assertEqual(self.state.read_bytes(),before)

    def test_reversed_save_cannot_mask_an_actual_profile_reorder(self):
        self.prepare()
        self.options.write_text('{options {mods '+self.canonical+'}}')
        before=self.state.read_bytes()
        self.assertFalse(slots.verify_prepared(self.rewrite(),self.state))
        with self.assertRaises(ValueError):
            slots.confirm_result(self.rewrite(playedGames='1'),self.state)
        self.assertEqual(self.state.read_bytes(),before)

    def test_reversed_save_still_checks_the_combined_army(self):
        self.prepare()
        before=self.state.read_bytes()
        self.prepared.army.parts=[part.replace('"crew"','"stranger"')
                                  for part in self.prepared.army.parts]
        self.assertFalse(slots.verify_prepared(self.rewrite(),self.state))
        self.assertEqual(self.state.read_bytes(),before)

    def test_verified_lobby_does_not_authorize_a_different_mod_on_return(self):
        self.prepare()
        self.assertTrue(slots.verify_prepared(self.rewrite(),self.state))
        verified=self.state.read_bytes()
        result=self.rewrite(playedGames='1',mods='"mod_77:0" "mod_99:0"')
        with self.assertRaises(ValueError):
            split(result,self.state,self.out,[])
        self.assertEqual(self.state.read_bytes(),verified)
