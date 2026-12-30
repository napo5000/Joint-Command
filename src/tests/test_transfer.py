from unittest import TestCase
from unittest.mock import patch
import test_conquest
from conquest import Save,join,deployment
from slots import prepare_slot,replace,restore,active
from transfer import Transfer,menu_action
from manager import pending


class TestPairing(TestCase):
    def setUp(self):
        f=test_conquest.TestCommand()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root=f.root
        self.host=Save(f.host.write(self.root,'Conquest 1',f.host.info,f.host.army))
        self.guest=Save(f.guest.write(self.root,'Conquest 2',f.guest.info,f.guest.army))

    def test_normal_slot_and_undo(self):
        path=join(self.host,self.guest,self.root)
        prepared=prepare_slot(self.host,path)
        self.assertEqual(prepared.info['name'],'"Conquest 1"')
        self.assertEqual(prepared.path,self.host.path)
        self.assertEqual(len(prepared.army.rows),4)
        state=active(self.host,self.root)
        self.assertIsNone(pending(self.root,state))
        old=restore(prepared,state)
        self.assertEqual(old.army.text(),self.host.army.text())
        self.assertIsNone(active(old,self.root))

    def test_conflict(self):
        original=self.guest.path.read_bytes()
        self.guest.path.write_bytes(original+b'modified')
        with self.assertRaises(ValueError):
            replace(self.guest,self.host,self.root/'backup')
        self.assertEqual(self.guest.path.read_bytes(),original+b'modified')

    def test_shared_slots_and_ambiguous_units(self):
        from conquest import ownership,split
        import json
        self.assertEqual(deployment(self.host,self.guest),[[1,1,1],[2,1,1]])
        path=join(self.host,self.guest,self.root)
        state_path=path.with_name('commanders.json')
        state=json.loads(state_path.read_text())
        battle=Save(path)
        battle.army.rows.reverse()
        self.assertEqual(ownership(state,battle.army),[1,1,0,0])
        # Both sides brought the same scout. Rebuilt IDs must not pick a side.
        first=battle.army.rows[0]
        battle.army.rows[0]=(first[0],first[1],' 0xbeef')
        self.assertEqual(ownership(state,battle.army),[None,1,0,0])
        battle.army.rows[0]=first
        battle.info['playedGames']='1'
        p1,p2=map(Save,split(battle,state_path,self.root,[]))
        for a in (p1,p2):
            self.assertIn((a.info['army']+'_tank',1),[(n,s) for n,s,_ in a.army.rows])
            self.assertEqual([r[1] for r in a.army.rows if r[0]=='scout'],[2])

    def test_gaps_do_not_renumber(self):
        self.guest.army.rows.append(('guns',5,' 0x9100'))
        self.assertEqual(deployment(self.host,self.guest),[[1,1,1],[2,1,1],[5,0,1]])

    def test_recipient_must_be_new_and_unique(self):
        from handoff import recipient
        name='friend'
        seen={name:[(20,20)]}
        self.assertIsNone(recipient(seen,seen,name))
        self.assertIsNone(recipient({name:[(1,1),(2,2)]},{},name))
        self.assertIsNone(recipient({'friend2':[(1,1)]},{},name))
        self.assertEqual(recipient(seen,{},name),(20,20))

    def test_navigation(self):
        lines={'load':[(800,400)],'delete':[(210,400)],'conquest 12':[(300,80)]}
        self.assertIsNone(menu_action(lines,'Conquest 1',False))
        self.assertEqual(menu_action(lines,'Conquest 12',False),('select',(300,80)))
        self.assertIsNone(menu_action(lines,'Conquest 12',True))
        lines['conquest 12'].append((400,120))
        self.assertIsNone(menu_action(lines,'Conquest 12',False))

class NativePlannerTests(TestCase):
    def test_restore_only_game(self):
        import goh_window as transfer
        def windows(callback, unused):
            for hwnd in (10, 20):
                callback(hwnd, 0)
        with patch.object(transfer,'enumerate_windows',windows), patch.object(transfer,'visible',return_value=True), \
             patch.object(transfer,'game_window',side_effect=[None,(20,42,0,0,0,0)]), \
             patch.object(transfer,'minimized',return_value=True), patch.object(transfer,'show_window') as restore_window, \
             patch.object(transfer,'activate') as activate:
            self.assertTrue(transfer.focus_game())
            restore_window.assert_called_once_with(20,9)
            activate.assert_called_once_with(20)

    def test_launch_only_if_closed(self):
        import goh_window as transfer
        with patch.object(transfer,'focus_game',side_effect=[True,False]), patch('winreg.OpenKey',side_effect=OSError), patch('os.startfile') as launch:
            transfer.launch_game()
            launch.assert_not_called()
            transfer.launch_game()
            launch.assert_called_once_with('steam://rungameid/400750')
