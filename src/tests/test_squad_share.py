import json
from queue import Queue
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch
from copy import deepcopy
from army_builder import Builder
from capacity import validate_pair
from conquest import refs
from slots import atomic_json
from squad_share import directory,send,event,resume,signature,split_share
import test_conquest


class SquadTests(TestCase):
    def setUp(self):
        f=test_conquest.TestCommand()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.out=f.root
        self.confirm=self.enterContext(patch('squad_share.confirm',return_value=True))
        self.rules=dict(economy=dict(total=30,caps=[30]*5),ammo={},factions={
            side:dict(units={side+'_tank':dict(cp=10,mp='50'),'scout':dict(cp=2,mp='10')},tech={},skipped=[])
            for side in ('usa','eng')})
        self.a=self.player(f.host,'host')
        self.b=self.player(f.guest,'guest')

    def player(self,save,role):
        planner=SimpleNamespace(model=Builder(save,self.rules),testing=False,rules_id='catalog',
                                images={},title_for=str,refresh=Mock(),clear_selection=Mock())
        return SimpleNamespace(role=role,net=SimpleNamespace(out=Queue(),connected=True,can_share=True),
            planner=planner,local=save,snapshot='same',rules_id='catalog',rules=self.rules,
            preparing=None,round_id=None,recovery=None,returned=None,waiting=None,save_draft=Mock())

    def test_retry_and_preserve(self):
        a,b=self.a,self.b
        src,dst=a.planner.model,b.planner.model
        before=[deepcopy(m.info) for m in (src,dst)]
        send(a,a.planner,0,self.out)
        packet=a.net.out.get_nowait()
        with self.assertRaises(ValueError):
            src.move(0,0)
        event(b,packet,self.out)
        b.net.out.get_nowait()  # simulate a lost acknowledgement
        resume(a,a.planner,self.out)
        send(a,a.planner,None,self.out)
        event(b,a.net.out.get_nowait(),self.out)
        event(a,b.net.out.get_nowait(),self.out)
        self.assertEqual(self.confirm.call_count,2)
        self.assertFalse(src.sharing)
        self.assertEqual(before,[src.info,dst.info])
        self.assertEqual(len(src.army.rows),3)
        self.assertEqual(len(dst.army.rows),5)
        self.assertEqual(dst.army.rows[-1][:2],('usa_tank',0))
        self.assertFalse(refs(dst.army.rows[-1][2]) & refs(dst.army.rows[0][2]))
        self.assertEqual(dst.army.text().count('{Link '),2)
        self.assertEqual(dst.army.text().count('{Inventory '),2)
        self.assertFalse(dst.history or src.history)
        with self.assertRaises(ValueError):
            dst.recruit('usa_tank',0)
        self.assertEqual(Builder(dst.draft,self.rules).used(),22)
        dst.move(4,1)
        self.rules['economy']['total']=60
        self.rules['economy']['caps']=[60]*5
        validate_pair(src.draft,dst.draft,self.rules)

    def test_move_vehicle_or_visiting_squad_keeps_the_other_card_and_own_driver(self):
        from planner import Planner
        planner=self.a.planner
        src=planner.model
        src.army.rows[2]=('scout',1,' 0x8033')
        src.army.parts.extend(['{Link 0x8033 {0x8000 "gunner"}}',
                               '{Tags "+garrisoned" "player_veh" 0x8000}'])
        before=src.army.text()
        src.move(0,1)
        self.assertFalse(src.history)
        self.assertEqual(src.army.text(),before)
        for index,stage,expected in [(0,0,[0,0,1,6]),(2,0,[1,0,0,6]),(2,2,[1,0,2,6])]:
            with self.subTest(index=index,stage=stage):
                planner.selected=('stage',index)
                Planner.move(planner,stage)
                self.assertEqual([row[1] for row in src.army.rows],expected)
                self.assertNotIn('"gunner"',src.army.text())
                self.assertIn('{Link 0x8001 {0x8000 "driver"}}',src.army.text())
                self.assertIn('+garrisoned',src.army.text())
                self.assertIn('item "ammo"',src.army.text())
                src.undo()
                self.assertEqual(src.army.text(),before)

    def test_unknown_link_does_not_move_or_partially_dismount(self):
        src=self.a.planner.model
        src.army.parts.extend(['{Link 0x8033 {0x8000 "gunner"}}','{Link 0x8000 {0xf002 "tow"}}'])
        before=src.army.text()
        with self.assertRaisesRegex(ValueError,'safely detach'):
            src.move(0,0)
        self.assertFalse(src.history)
        self.assertEqual(src.army.text(),before)

    def test_reject(self):
        for cause in ('limit','decline','closed'):
            with self.subTest(cause=cause):
                a,b=self.b,self.a
                src,dst=a.planner.model,b.planner.model
                before=[m.army.text() for m in (src,dst)]
                dst.economy['total']=15 if cause=='limit' else 30
                self.confirm.side_effect=[True,False]
                send(a,a.planner,0,self.out)
                packet=a.net.out.get_nowait()
                if cause=='closed':
                    b.planner=None
                event(b,packet,self.out)
                event(a,b.net.out.get_nowait(),self.out)
                self.assertFalse(src.sharing)
                self.assertEqual(before,[src.army.text(),dst.army.text()])

    def test_unknown_captured_vehicle_is_reserve_only_and_leaves_visiting_crew(self):
        from test_debrief import trophy
        a,b=self.a,self.b
        src,dst=a.planner.model,b.planner.model
        src.draft.army=src.army.combine(trophy())
        send(a,a.planner,4,self.out)
        event(b,a.net.out.get_nowait(),self.out)
        b.net.out.get_nowait()  # Lost ack. No duplicated gear on retry.
        resume(a,a.planner,self.out)
        send(a,a.planner,None,self.out)
        event(b,a.net.out.get_nowait(),self.out)
        event(a,b.net.out.get_nowait(),self.out)
        self.assertEqual(self.confirm.call_count,2)
        self.assertNotIn('t3476_40',src.army.text())
        self.assertEqual(src.army.rows[-1][0],'crew')
        self.assertEqual(src.army.text().count('boots'),1)
        self.assertEqual(dst.army.rows[-1][:2],('t3476_40',0))
        self.assertNotIn('boots',dst.army.text())
        self.assertEqual(dst.army.text().count('driver'),1)
        with self.assertRaisesRegex(ValueError,'Unsupported'):
            dst.move(len(dst.army.rows)-1,1)
        self.assertEqual(dst.army.rows[-1][1],0)

    def test_last_visitor_leaves_gun_empty(self):
        from test_debrief import trophy
        army=trophy()
        army.parts.append('{Tags "+garrisoned" "player_veh" 0xf045}')
        for selected in (0,1):
            pair=split_share(army,selected)
            gun,crew=pair[selected],pair[1-selected]
            self.assertIn('{Tags "player_veh" 0xf045}',gun.parts)
            self.assertIn('boots',crew.text())
            self.assertNotIn('+garrisoned',gun.text())
            self.assertIn('+garrisoned',army.text())

    def test_recaptured_gun_and_infantry_share_separately(self):
        a,b=self.a,self.b
        src,dst=a.planner.model,b.planner.model
        seat='{Link 0x8033 {0x8000 "gunner"}}'
        src.army.parts.extend([seat,'{Inventory 0x8033 {box {item "boots"}}}'])
        before=src.army.text()
        gun,infantry=split_share(src.army,0)
        self.assertEqual(src.army.text(),before)
        self.assertEqual(gun.rows,[('usa_tank',0,src.army.rows[0][2])])
        self.assertEqual(infantry.rows,src.army.rows[1:])
        self.assertCountEqual(gun.parts+infantry.parts+[seat],src.army.parts)
        self.assertIn('{Link 0x8001 {0x8000 "driver"}}',gun.parts)
        self.assertIn('boots',infantry.text())
        # Selecting the passenger instead must leave the gun and its driver.
        dst.economy['total']=13
        send(a,a.planner,2,self.out)
        self.assertEqual(self.confirm.call_args.args[1],'scout')
        event(b,a.net.out.get_nowait(),self.out)
        event(a,b.net.out.get_nowait(),self.out)
        self.assertIn('Not enough army CP',a.planner.notice)
        self.assertEqual(src.army.text(),before)
        dst.economy['total']=14
        send(a,a.planner,2,self.out)
        event(b,a.net.out.get_nowait(),self.out)
        event(a,b.net.out.get_nowait(),self.out)
        self.assertEqual(dst.used(),14)
        self.assertEqual(dst.army.rows[-1][:2],('scout',0))
        self.assertIn('boots',dst.army.text())
        self.assertNotIn(seat,src.army.parts)
        self.assertIn('{Link 0x8001 {0x8000 "driver"}}',src.army.parts)
        self.assertNotIn('boots',src.army.text())

    def test_legacy_pending_group_retries_without_duplicating_either_row(self):
        a,b=self.a,self.b
        src,dst=a.planner.model,b.planner.model
        src.army.parts.append('{Link 0x8033 {0x8000 "gunner"}}')
        group=src.army.subset([0,None,0,None])
        kept=src.army.subset([None,0,None,6])
        merged=dst.army.combine(group)
        token='b'*32
        packet=dict(kind='share_squad',token=token,snapshot=a.snapshot,rules_id=a.rules_id,scene=group.text())
        atomic_json(directory(a,self.out)/'pending.json',dict(packet=packet,index=0,group=[0,2],
                    before=signature(src.army),after=signature(kept)))
        atomic_json(directory(b,self.out)/(token+'.json'),dict(before=signature(dst.army),after=signature(merged)))
        resume(a,a.planner,self.out)
        for _ in range(2):
            send(a,a.planner,None,self.out)
            event(b,a.net.out.get_nowait(),self.out)
            reply=b.net.out.get_nowait()
            self.assertTrue(reply['accepted'])
        event(a,reply,self.out)
        self.assertEqual(dst.army.text(),merged.text())
        self.assertEqual(src.army.text(),kept.text())
        self.assertEqual(self.confirm.call_count,1)

    def test_unknown_cross_row_record_refuses_to_split(self):
        army=self.a.planner.model.army
        army.parts.append('{Tags "coupled" 0x8000 0x8033}')
        before=army.text()
        with self.assertRaisesRegex(ValueError,'spans multiple'):
            split_share(army,0)
        self.assertEqual(army.text(),before)

    def test_packet_cannot_smuggle_a_second_squad_even_with_a_link(self):
        a,b=self.a,self.b
        send(a,a.planner,0,self.out)
        packet=a.net.out.get_nowait()
        group=a.planner.model.army.subset([0,None,0,None])
        for token in ('1'*32,'2'*32):
            event(b,dict(packet,scene=group.text(),token=token),self.out)
            self.assertFalse(b.net.out.get_nowait()['accepted'])
            self.assertEqual(len(b.planner.model.army.rows),4)
            group.parts.append('{Link 0x8033 {0x8000 "gunner"}}')
