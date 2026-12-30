import json
import unittest
from types import SimpleNamespace

from ally_roster import decode, decode_unlocks, deployment, groups, unlocked
from capacity import online_rules


class AllyRosterTests(unittest.TestCase):
    def test_modded_stages_and_shared_squads(self):
        rules=online_rules(dict(economy=dict(caps=[41,64,78,90,110],total=420),
                                factions={'a':{'units':{'scout':{'cp':3}}},
                                          'b':{'units':{'truck':{'cp':5}}}}))
        army=SimpleNamespace(rows=[('scout',1,'a'),('truck',3,'b'),('truck',3,'c'),
                                   ('scout',0,'reserve'),('captured',4,'d')])
        data=deployment(SimpleNamespace(army=army))
        rows=decode(json.loads(json.dumps(data)))
        self.assertEqual(rows,data)
        self.assertEqual([s[0] for s in groups(rows,rules,'a',{})],['I','III','IV'])
        save=SimpleNamespace(info={'unlockedResearch':'{"reinforcement_stage_2"} {"reinforcement_stage_5"}'})
        visible=decode_unlocks(json.loads(json.dumps(unlocked(save))))
        self.assertEqual(visible,(2,5))
        self.assertEqual(decode_unlocks([True,0,6,'3']),())
        stages=list(groups(rows,rules,'a',{},visible))
        self.assertEqual([s[1] for s in stages],['3/20.5','0/32','10/39','0+?/45','0/55'])
        self.assertEqual(len(stages[2][2]),2)
        self.assertEqual(decode([]),())

    def test_invalid_preview_ignored(self):
        for rows in (None,{},['ab'],[[{},2]],[['x',True]],[['x',0]],[['x',7]],
                     [['x',1]]*1025,[['x'*161,1]]):
            self.assertIsNone(decode(rows))
