from unittest import TestCase
from reinforcements import window


class ScrollingTests(TestCase):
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
