from queue import Queue
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch
from copy import deepcopy
from army_builder import Builder
from capacity import validate_pair
from conquest import Save,refs
from squad_share import send,event,resume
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

    def test_unknown_captured_vehicle_from_crew_selection_is_reserve_only(self):
        from test_debrief import trophy
        a,b=self.a,self.b
        src,dst=a.planner.model,b.planner.model
        src.draft.army=src.army.combine(trophy())
        send(a,a.planner,len(src.army.rows)-1,self.out)
        event(b,a.net.out.get_nowait(),self.out)
        b.net.out.get_nowait()  # Lost ack. No duplicated gear on retry.
        resume(a,a.planner,self.out)
        send(a,a.planner,None,self.out)
        event(b,a.net.out.get_nowait(),self.out)
        event(a,b.net.out.get_nowait(),self.out)
        self.assertEqual(self.confirm.call_count,2)
        self.assertNotIn('t3476_40',src.army.text())
        self.assertEqual([r[0] for r in dst.army.rows[-2:]],['t3476_40','crew'])
        self.assertEqual(dst.army.text().count('boots'),1)
        self.assertEqual(dst.army.text().count('driver'),2)
        with self.assertRaisesRegex(ValueError,'Unsupported'):
            dst.move(len(dst.army.rows)-1,1)
        self.assertEqual([r[1] for r in dst.army.rows[-2:]],[0,0])

    def test_linked_rows_share_all_costs_and_move_together(self):
        from test_debrief import trophy
        self.rules['captures']={'t3476_40':dict(cp=14,mp='120'),'crew':dict(cp=5,mp='20')}
        a,b=self.a,self.b
        src,dst=a.planner.model,b.planner.model
        src.draft.army=src.army.combine(trophy())
        send(a,a.planner,4,self.out)
        event(b,a.net.out.get_nowait(),self.out)
        event(a,b.net.out.get_nowait(),self.out)
        self.assertIn('Not enough army CP',a.planner.notice)
        self.assertEqual(len(src.army.rows),6)
        self.assertEqual(len(dst.army.rows),4)
        dst.economy['total']=40
        send(a,a.planner,4,self.out)
        event(b,a.net.out.get_nowait(),self.out)
        event(a,b.net.out.get_nowait(),self.out)
        self.assertEqual(dst.used(),31)
        dst.economy['caps'][0]=25
        with self.assertRaisesRegex(ValueError,'CP'):
            dst.move(4,1)
        self.assertEqual([r[1] for r in dst.army.rows[-2:]],[0,0])
        dst.economy['caps'][0]=30
        dst.move(5,1)
        self.assertEqual([r[1] for r in dst.army.rows[-2:]],[1,1])
        self.assertEqual(dst.used(1),29)

    def test_packet_cannot_smuggle_a_second_unlinked_squad(self):
        a,b=self.a,self.b
        send(a,a.planner,0,self.out)
        packet=a.net.out.get_nowait()
        packet['scene']=a.planner.model.army.subset([0,None,0,None]).text()
        event(b,packet,self.out)
        self.assertFalse(b.net.out.get_nowait()['accepted'])
        self.assertEqual(len(b.planner.model.army.rows),4)
