from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from campaign_names import WORDS, draw


class CampaignNames(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.out = self.home/'Joint Command'

    def test_draws_survive_reopening_and_exhaust_each_round(self):
        self.assertEqual(len(set(WORDS)), 500)
        self.assertEqual(len(WORDS), 500)
        self.assertTrue(all(w.isascii() and w.isalpha() and w.isupper() for w in WORDS))
        for suffix in ('', '2'):
            names = {draw(self.home, self.out) for _ in range(500)}
            self.assertEqual(names, {'JC-'+w+suffix for w in WORDS})
        self.assertTrue(draw(self.home, self.out).endswith('3'))

    def test_existing_saves_and_simultaneous_launchers(self):
        live = self.home/'profiles/123/campaign'
        managed = self.out/'Campaigns/456'
        for folder in (live, managed):
            folder.mkdir(parents=True)
        for i, word in enumerate(WORDS):
            if word not in ('CANDY','HONEY'):
                ((live, managed)[i%2]/('jc-'+word.lower()+'.sav')).touch()
        with ThreadPoolExecutor(2) as pool:
            names = list(pool.map(lambda _: draw(self.home, self.out), range(2)))
        self.assertEqual(set(names), {'JC-CANDY','JC-HONEY'})
        self.assertTrue(draw(self.home, self.out).endswith('2'))
