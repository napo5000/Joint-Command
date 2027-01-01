"""Exercise the same quotes, edits and undo as the Veterans buttons."""
from decimal import Decimal
from unittest import TestCase
from unittest.mock import Mock, patch

from conquest import Army, DEAD
from planner import Planner, RED
import test_maintenance
import test_replacement_crew
import test_sale


def editor(fixture):
    fixture.setUp()
    p=Planner.__new__(Planner)
    p.model=fixture.b
    p.selected=('army',0)
    p.images={}
    p.refresh=Mock()
    p.command=Mock()
    p.notice=''
    return p


class SupplyActionTests(TestCase):
    def setUp(self):
        self.p=editor(test_maintenance.MaintenanceTests())
        self.b=self.p.model

    def test_full_quote_single_click_single_undo(self):
        b,p=self.b,self.p
        before=b.army.text(),b.info.copy()
        self.assertEqual(b.resupply([0,0]),(Decimal('96.25'),Decimal('4.06')))
        self.assertEqual((b.army.text(),b.info),before)
        with patch('planner.messagebox.askyesno') as ask:
            p.supply_button(False)
            name,fn,active,prices=p.command.call_args.args
            self.assertEqual((name,active),('Resupply',True))
            self.assertEqual(prices,[('96.25','mp',Decimal('23.75')),('4.06','ap',Decimal('.94'))])
            fn()
            ask.assert_not_called()
        self.assertEqual((b.info['mp'],b.info['ap']),('23.75','0.94'))
        self.assertNotIn(DEAD,b.army.rows[0][2])
        Army(b.army.text())
        self.assertEqual(b.resupply([0]),(0,0))
        p.supply_button(False)
        self.assertFalse(p.command.call_args.args[2])
        b.undo()
        self.assertEqual((b.army.text(),b.info),before)

    def test_partial_ap_still_replaces_crew_and_fills_affordable_rounds(self):
        b,p=self.b,self.p
        b.info['ap']='0.25'
        p.supply_button(True)
        name,fn,active,prices=p.command.call_args.args
        self.assertEqual((name,active),('Resupply all',True))
        self.assertEqual([bal<0 for _,_,bal in prices],[False,True])
        with patch('planner.messagebox.askyesno') as ask:
            fn()
            ask.assert_not_called()
        self.assertEqual((b.info['mp'],b.info['ap']),('113.75','0.01'))
        self.assertIn('Partially',p.notice)
        self.assertIn(test_maintenance.TRACK,b.army.text())
        self.assertNotIn(DEAD,b.army.rows[0][2])
        self.assertEqual(b.resupply([0],True),(0,0))
        self.assertEqual(len(b.history),1)
        self.assertEqual(b.resupply([0]),(90,Decimal('3.82')))

    def test_selected_and_all_spend_only_on_requested_cards(self):
        b,p=self.b,self.p
        b.draft.army=b.army.combine(b.army)
        b.info.update(mp='0',ap='10')
        p.selected=('stage',1)
        self.assertEqual(p.supply_indices(False),(1,))
        p.resupply(False)
        self.assertEqual(b.info['ap'],'9.54')
        self.assertEqual(b.resupply([0])[1],Decimal('4.06'))
        self.assertEqual(b.resupply([1])[1],Decimal('3.6'))
        p.resupply(True)
        self.assertEqual(b.info['ap'],'9.08')
        self.assertEqual(len(b.history),2)

    def test_captured_gun_fills_only_two_of_four_seats(self):
        p=editor(test_replacement_crew.CapturedCrewTests())
        b=p.model
        b.info.update(mp='13',ap='0')
        before=b.army.text()
        p.supply_button(False)
        _,fn,active,prices=p.command.call_args.args
        self.assertTrue(active)
        self.assertEqual(prices,[('25','mp',-12)])
        fn()
        self.assertEqual(b.army.rows[0][2].count(DEAD),2)
        self.assertEqual(b.army.text().count('mp/red/mid/gunner'),2)
        self.assertEqual(b.info['mp'],'0.5')
        p.supply_button(False)
        self.assertEqual(p.command.call_args.args[-1],[('12.5','mp',-12)])
        p.resupply(False)
        self.assertIn('Not enough',p.notice)
        b.undo()
        self.assertEqual(b.army.text(),before)

    def test_unknown_mod_crew_still_allows_priced_ammo(self):
        b,p=self.b,self.p
        b.army.parts[0]=b.army.parts[0].replace('0x8000','0x8000 {CapturedByUser}')
        b.units['unit']=dict(b.units['unit'],owned_only=True)
        p.supply_button(False)
        _,fn,active,prices=p.command.call_args.args
        self.assertTrue(active)
        self.assertEqual(prices[0][0],'90')
        fn()
        self.assertIn('crew',p.notice)
        self.assertIn(DEAD,b.army.rows[0][2])
        self.assertEqual(b.info['ap'],'0.94')

    def test_button_marks_only_the_short_amount_red(self):
        p=self.p
        p.a=Mock(s=1,u=round)
        p.theme=Mock()
        p.view=Mock(elements={},labels={})
        p.view.text.return_value='Resupply'
        p.skin=Mock()
        p.skin.face.return_value.width=28
        p.icon=Mock()
        p.hits=[]
        with patch('planner.button',return_value=(26,'white','body')):
            p.action(10,20,300,'Resupply',Mock(),True,[('20','mp',-1),('0.6','ap',0)])
        self.assertEqual([c.args[2] for c in p.a.text.call_args_list if c.args[4]==RED],['20'])
        self.assertEqual([c.args[1] for c in p.icon.call_args_list],['mp','ap'])
        self.assertEqual(len(p.hits),1)

    def test_sell_preview_equals_credit_without_selling_linked_squad(self):
        p=editor(test_sale.VeteranSaleTests())
        p.clear_selection=Mock()
        p.title_for=str
        p.sell_button(0)
        name,fn,active,credit=p.command.call_args.args
        self.assertEqual((name,active,credit),('Sell',True,('+144','mp',0)))
        with patch('planner.messagebox.askyesno',return_value=True):
            fn()
        self.assertEqual(p.model.info['mp'],'244.5')
        self.assertEqual([row[0] for row in p.model.army.rows],['squad'])
