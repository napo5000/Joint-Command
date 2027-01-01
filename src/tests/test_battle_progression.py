"""Campaign record patterns found in GOH format 9 and Workshop campaigns."""
from unittest import TestCase

import debrief
from conquest import Army, Save, join, ownership, read_state, refs, split
import test_conquest


class ProgressionTests(TestCase):
    def setUp(self):
        fixture=test_conquest.TestCommand()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.host,self.guest,self.root=fixture.host,fixture.guest,fixture.root
        for save in (self.host,self.guest):
            save.info['mods']='"mod_2905667604:0"'

    def battle(self):
        path=join(self.host,self.guest,self.root,native=True)
        self.state=path.with_name('commanders.json')
        battle=Save(path)
        battle.info['playedGames']='1'
        self.meta=read_state(self.state,battle)
        return battle

    def test_veteran_survives_next_deployment_and_equipment_score_is_separate(self):
        battle=self.battle()
        # GOH writes kills and scores for both the gun and the soldier.
        army=battle.army
        for i,p in enumerate(army.parts):
            if p.startswith('{Human "scout" 0x8033 '):
                army.parts[i]=p[:-1]+' {Extender "vitality" {Veterancy 8}} {InfantryKills 12} {Score 25.875}}'
            if p.startswith('{Entity "usa_tank" '):
                army.parts[i]=p[:-1]+' {TankKills 4} {Score 45.35}}'
        # Remove one crew member, leaving both old and new empty slots.
        army.parts=[p for p in army.parts if '0x8001' not in refs(p)]
        army.rows[0]=('usa_tank',1,' 0x8000 0xffffffff 0xffffffff')
        army.rows.reverse()
        host,guest=map(Save,split(battle,self.state,self.root,[]))
        report=debrief.host_report(self.meta,host)
        self.assertEqual(report.before['soldiers'],2)
        self.assertEqual(report.after,dict(soldiers=1,equipment=2,ranks={'8':1},xp='25.875'))
        self.assertEqual(report.changes,(('usa_tank','2 → 1 members'),))
        self.assertEqual(debrief.report(self.guest.info,self.guest.army,guest).after['xp'],'0')
        again=Save(join(host,guest,self.root,native=True)).army.text()
        for field in ('{Score 25.875}','{Veterancy 8}','{InfantryKills 12}','{TankKills 4}','{Score 45.35}'):
            self.assertEqual(again.count(field),1)

    def test_recaptured_original_gun_does_not_take_allied_infantry(self):
        battle=self.battle()
        scout=next(iter(refs(battle.army.rows[3][2])))
        seat=f'{{Link {scout} {{0x8000 "gunner"}}}}'
        battle.army.parts.extend([seat, f'{{Inventory {scout} {{box {{item "medkit"}}}}}}'])
        before=battle.army.text()
        self.assertEqual(ownership(self.meta,battle.army),[0,0,1,1])
        host,guest=map(Save,split(battle,self.state,self.root,[]))
        self.assertEqual(battle.army.text(),before)
        self.assertIn('usa_tank',host.army.text())
        self.assertIn('{Link 0x8001 {0x8000 "driver"}}',host.army.text())
        self.assertNotIn(seat,host.army.text()+guest.army.text())
        self.assertNotIn('medkit',host.army.text())
        self.assertIn('medkit',guest.army.text())
        self.assertEqual([r[:2] for r in guest.army.rows if r[0]=='scout'],[('scout',2)])

    def test_duplicate_model_capture_cannot_inherit_original_stage(self):
        battle=self.battle()
        battle.army.rows.append(('eng_tank',1,' 0xf045 0xffffffff'))
        battle.army.parts.append('{Entity "eng_tank" 0xf045 {MID 65000}}')
        reserve=set()
        meta=dict(self.meta,controllers={'0xf045':1})
        self.assertEqual(ownership(meta,battle.army,reserve),[0,0,1,1,1])
        self.assertEqual(reserve,{4})

    def test_same_model_return_does_not_hide_reserve_or_member_changes(self):
        before=self.host.army.rows.copy()
        self.host.army.rows[0]=('usa_tank',0,' 0x8000 0xffffffff 0xffffffff')
        self.host.army.parts=[p for p in self.host.army.parts if '0x8001' not in refs(p)]
        report=debrief.report(self.host.info,before,self.host)
        self.assertEqual(report.captures,())
        self.assertEqual(report.changes,(('usa_tank','+1 in reserve, total unchanged'),
                                         ('usa_tank','2 → 1 members')))

    def test_borrowed_scout_returns_to_guest_and_unclaimed_gun_to_host_reserve(self):
        battle=self.battle()
        scout=next(iter(refs(battle.army.rows[3][2])))
        battle.army.rows.append(('gun',0,' 0xf045 0xffffffff'))
        battle.army.parts.extend(['{Entity "gun" 0xf045 {CapturedByUser}}',
                                  '{Tags "+garrisoned" "bot_veh" 0xf045}',
                                  '{Inventory 0xf045 {box {item "shell"}}}',
                                  f'{{Link {scout} {{0xf045 "gunner"}}}}'])
        original=battle.army.text()
        owners=ownership(self.meta,battle.army)
        self.assertEqual(owners,[0,0,1,1,0])
        self.assertEqual(debrief.review_groups(battle.army,owners),[])
        host,guest=map(Save,split(battle,self.state,self.root,[]))
        self.assertEqual(original,battle.army.text())
        self.assertNotIn('"gunner"',host.army.text())
        self.assertNotIn('"gunner"',guest.army.text())
        self.assertNotIn('+garrisoned',host.army.text())
        self.assertIn('bot_veh',host.army.text())
        self.assertIn('"shell"',host.army.text())
        self.assertIn(('scout',2),[r[:2] for r in guest.army.rows])
        self.assertIn(('gun',0),[r[:2] for r in host.army.rows])
        self.assertEqual(debrief.host_report(self.meta,host).captures,(('gun',1),))
        self.assertEqual(debrief.report(self.guest.info,self.guest.army,guest).captures,())

    def test_deploy_scout_leaves_borrowed_equipment_in_reserve(self):
        self.guest.army.parts.extend(['{Link 0x8033 {0xf002 "gunner"}}',
                                      '{Tags "+garrisoned" "player_veh" 0xf002}'])
        before=self.guest.army.text()
        battle=self.battle()
        self.assertEqual(self.guest.army.text(),before)
        self.assertNotIn('"gunner"',battle.army.text())
        _,guest=map(Save,split(battle,self.state,self.root,[]))
        self.assertNotIn('+garrisoned',guest.army.text())
        self.assertIn('"player_veh"',guest.army.text())
        self.assertIn(('reserve',0),[r[:2] for r in guest.army.rows])
        self.assertIn(('scout',2),[r[:2] for r in guest.army.rows])

    def test_only_cross_wave_seats_are_cleared_on_export(self):
        for save in (self.host,self.guest):
            save.army.parts.append('{Link 0x8033 {0x8000 "gunner"}}')
        self.guest.army.rows[2]=('scout',1,' 0x8033')
        battle=self.battle()
        self.assertEqual(battle.army.text().count('"gunner"'),1)
        self.assertEqual(battle.army.text().count('"driver"'),2)
        host,guest=map(Save,split(battle,self.state,self.root,[]))
        self.assertNotIn('"gunner"',host.army.text())
        self.assertIn('"gunner"',guest.army.text())
        self.assertIn('"gunner"',self.host.army.text())

    def test_unknown_equipment_link_cannot_be_split(self):
        self.guest.army.parts.append('{Link 0x8000 {0xf002 "tow"}}')
        with self.assertRaisesRegex(ValueError,'Commander 2: eng_tank'):
            self.battle()

    def test_quoted_mod_data_and_high_mission_ids(self):
        army=Army()
        army.rows=[('radio',1,' 0x8000')]
        note=r'{Note "radio \" 0x8000 {MID 65535} {Veterancy 9} {Score 14}"}'
        army.parts=['{Human "radio" 0x8000 {MID 65535} '+note+'}']
        both=army.combine(army)
        self.assertEqual(both.text().count(note),2)
        self.assertEqual(debrief.roster_stats(both)['xp'],'0')
        ledger=bytearray([2])*65536
        self.assertEqual(debrief.controllers(both,ledger),{'0x8000':1,'0x8001':1})
