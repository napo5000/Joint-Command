from unittest import TestCase
from unittest.mock import Mock
from army_builder import Builder
from reinforcements import Reinforcements, window


class ScrollingTests(TestCase):
    def test_cached_prices_refresh_when_a_unit_becomes_unaffordable(self):
        model=Builder.__new__(Builder)
        model.units={'gun':{'mp':'360'},'scout':{'mp':'25'},'support':{'sp':'1.5'}}
        model.draft=Mock(info={'mp':'360','sp':'1.5'})
        view=Mock(query='',support=False,model=model,known=set(model.units),
                  scale=1,offset={'store':0},card_tops={})
        store=Reinforcements()
        def prices():
            store.layout(view,0,620,3,False,0,900)
            return {token[0]:token for token in store.visible}
        original=prices()
        model.info['mp']='81'
        reduced=prices()
        self.assertNotEqual(original['gun'],reduced['gun'])
        self.assertEqual(original['scout'],reduced['scout'])
        model.info['mp']='360'
        self.assertEqual(original,prices())
        view.support=True
        support=prices()
        model.info['mp']='0'
        self.assertEqual(support,prices())
        model.info['sp']='1.4999'
        self.assertNotEqual(support,prices())

    def test_partial_cards_and_bounded_buffer(self):
        for count in (0,3,29,206):
            for offset in range(max(1,((count+6)//7)*237-859)):
                visible=[i for i in range(count) if 357-213<368+i//7*237-offset<1206]
                for forward in (False,True):
                    shown,ahead=window(count,7,offset,forward)
                    self.assertEqual(list(shown),visible)
                    self.assertLessEqual(len(ahead),7)
                    if ahead:
                        self.assertTrue(0<=ahead[0]<=ahead[-1]<count)
                        self.assertEqual(ahead.start if forward else ahead.stop,
                                         shown.stop if forward else shown.start)
