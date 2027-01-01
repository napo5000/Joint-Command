"""Regression tests for split ownership, captures and personal after-action reports."""
from decimal import Decimal
import json
from unittest import TestCase

import test_conquest
from conquest import Army, Save, join, split, ownership, read_state, RESOURCES
import debrief
from slots import active, atomic_json, prepare_slot, resolve_campaign
from ui_sandbox import live_copy, export_test


def trophy(crew=True):
    group=Army()
    group.rows=[('t3476_40',0,' 0xf045')]
    group.parts=['{Entity "t3476_40" 0xf045 {MID 811}}']
    if crew:
        group.rows.append(('crew',0,' 0xf046'))
        group.parts+=['{Human "tanker" 0xf046 {MID 812}}','{Link 0xf046 {0xf045 "driver"}}',
                      '{Inventory 0xf046 {box {item "boots"}}}']
    return group


class BattleTests(TestCase):
    def setUp(self):
        f=test_conquest.TestCommand()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root=f.root
        self.host=Save(f.host.write(self.root,'Host',f.host.info,f.host.army))
        self.guest=f.guest
        self.host.info['mods']=self.guest.info['mods']='"maps:1" "forces:0"'
        self.joint=join(self.host,self.guest,self.root,native=True,orders='JointCommand|version')
        self.state=self.joint.with_name('commanders.json')
        self.battle=Save(self.joint)
        self.battle.info['playedGames']='1'
        self.meta=read_state(self.state,self.battle)

    def test_mod_survivor_tags_rank_and_score_follow_the_correct_scout(self):
        from conquest import refs
        battle=self.battle
        # Both players started with the same scout name, MID and entity ID.
        scout=next(iter(refs(battle.army.rows[3][2])))
        for i,part in enumerate(battle.army.parts):
            if scout not in refs(part):
                continue
            if part.startswith('{Tags '):
                battle.army.parts[i]=part.replace('{Tags ','{Tags "mir_evacuated" ',1)
            if part.startswith('{Human '):
                battle.army.parts[i]=part[:-1]+' {Extender "vitality" {Veterancy 3}} {Score 12.5}}'
        battle.army.rows.reverse()
        self.assertEqual(ownership(self.meta,battle.army),[1,1,0,0])
        host,guest=map(Save,split(battle,self.state,self.root,[]))
        for field in ('"mir_evacuated"','{Veterancy 3}','{Score 12.5}'):
            self.assertNotIn(field,host.army.text())
            self.assertIn(field,guest.army.text())
        self.assertNotIn('jc_n',guest.army.text())

    def test_native_marks_and_personal_totals(self):
        s=self.battle
        self.assertEqual(s.info['mods'],self.host.info['mods'])
        self.assertNotIn('orders',self.meta)
        self.assertEqual(ownership(self.meta,s.army),[0,0,1,1])
        s.army.rows.reverse()
        self.assertEqual(ownership(self.meta,s.army),[1,1,0,0])
        s.info.update(mp='383.5',ap='904',rp='9.5',sp='3')
        a,b=map(Save,split(s,self.state,self.root,[]))
        report=debrief.host_report(self.meta,a)
        self.assertEqual(report.gains,dict(mp='2',ap='2',rp='1',sp='1'))
        self.assertEqual(report.changes,())
        for original,after in [(self.host,a),(self.guest,b)]:
            self.assertEqual(sorted((r[0],r[1]) for r in original.army.rows),
                             sorted((r[0],r[1]) for r in after.army.rows))
            self.assertNotIn('jc_',after.army.text())
            self.assertIn('"_user" "player"',after.army.text())
            self.assertEqual(original.info['mods'],after.info['mods'])
            for k in RESOURCES:
                self.assertEqual(Decimal(after.info[k])-Decimal(original.info[k]),Decimal(report.gains[k]))

    def test_linked_vehicle_follows_controller_and_stays_whole(self):
        s=self.battle
        s.army=s.army.combine(trophy())
        ledger=bytearray(65536)
        ledger[811]=2
        ledger[812]=2
        self.assertFalse(debrief.controllers(s.army,b''))
        record=dict(round=self.meta['native'],digest=s.digest,owners=debrief.controllers(s.army,ledger))
        file=self.state.with_name('control.json')
        file.write_text('{')
        self.assertEqual(ownership(read_state(self.state,s),s.army)[-2:],[0,0])
        for bad in [dict(record,round='previous'),dict(record,digest='old')]:
            atomic_json(file,bad)
            self.assertEqual(ownership(read_state(self.state,s),s.army)[-2:],[0,0])
        atomic_json(file,record)
        self.assertEqual(ownership(read_state(self.state,s),s.army)[-2:],[1,1])
        host,guest=map(Save,split(s,self.state,self.root,[]))
        self.assertNotIn('t3476',host.army.text())
        self.assertIn('t3476',guest.army.text())
        self.assertIn('driver',guest.army.text())
        self.assertIn('boots',guest.army.text())
        self.assertIn(('t3476_40','+1 in reserve'),
                      debrief.report(self.guest.info,self.guest.army.rows,guest).changes)

    def test_conflicting_crew_or_unobserved_capture_goes_to_host(self):
        s=self.battle
        s.army=s.army.combine(trophy())
        for evidence in ({},{'0xf045':0,'0xf046':1},{'0xf046':0}):
            meta=dict(self.meta,controllers=evidence)
            owners=ownership(meta,s.army)
            self.assertEqual(owners[-2:],[0,0])
            self.assertEqual(debrief.review_groups(s.army,owners),[])
        with self.assertRaisesRegex(ValueError,'unresolved'):
            split(s,self.state,self.root,[0,1])
        a,b=map(Save,split(s,self.state,self.root,[]))
        self.assertIn('boots',a.army.text())
        self.assertNotIn('boots',b.army.text())

    def test_duplicate_mission_ids_and_same_model_are_not_proof(self):
        group=trophy()
        group.parts[1]=group.parts[1].replace('812','811')
        ledger=bytearray(65536)
        ledger[811]=2
        self.assertEqual(debrief.controllers(group,ledger),{})
        group.rows[0]=('usa_tank',1,group.rows[0][2])
        reserve=set()
        self.assertEqual(ownership(self.meta,group,reserve),[0,0])
        self.assertEqual(reserve,{0,1})

    def test_casualties_and_lost_squads(self):
        old=self.host.army
        after=old.subset([None,0,2,6])
        self.host.army=after
        summary=debrief.report(self.host.info,old.rows,self.host)
        self.assertEqual(summary.changes,(('usa_tank','1 lost'),))
        before=[('squad',1,' 0x8000 0x8001')]
        self.host.army.rows=[('squad',1,' 0x8000 0xffffffff')]
        self.assertEqual(debrief.report(self.host.info,before,self.host).changes,(('squad','2 → 1 members'),))

    def test_missed_lobby_recovers_real_test_slot_with_casualties_and_new_ids(self):
        local=prepare_slot(self.host,self.joint)
        (self.root/'profiles/123/campaign').mkdir(parents=True)
        exported=export_test(self.root,'123',local)
        name=exported.info['name'].strip('"')
        survivors=exported.army.subset([None,None,None,2])
        from conquest import refs
        unit=next(iter(refs(survivors.rows[0][2])))
        survivors=Army(survivors.text().replace(unit,'0xbb09'))
        info=dict(exported.info,playedGames='1',seed='3819277253',
                  mapPoints='{\r\n {name test} {risk low} {reward ammo} {ownerTeam b}\r\n}')
        exported.write(self.root,name,info,survivors).replace(exported.path)
        before=exported.path.read_bytes()
        actual=live_copy(exported,self.state,local)
        self.assertEqual(actual.path,exported.path)
        self.assertEqual(exported.path.read_bytes(),before)
        self.assertEqual(json.loads(self.state.read_bytes())['lobby_seed'],info['seed'])
        result=Save(local.path)
        self.assertEqual(ownership(read_state(self.state,result),result.army),[1])
        paths=split(result,self.state,self.root,[])
        self.assertTrue(all(Save(p).info['seed']==self.host.info['seed'] for p in paths))

    def test_restarted_host_can_identify_next_day_before_observing_the_lobby(self):
        local=prepare_slot(self.host,self.joint)
        info=dict(local.info,playedGames='1',seed='3214500000')
        folder=self.root/'result'
        folder.mkdir()
        local.write(folder,'Host',info,local.army).replace(local.path)
        result,found=resolve_campaign(self.host,local.path,self.root)
        self.assertEqual(found,self.state)
        self.assertEqual(json.loads(found.read_bytes())['lobby_seed'],info['seed'])
        self.assertEqual(active(result,self.root),found)

    def test_missed_lobby_never_adopts_an_unproven_result(self):
        from copy import deepcopy
        from joint_orders import clear
        local=prepare_slot(self.host,self.joint)
        original=self.state.read_bytes()
        local.info.update(playedGames='1',seed='200')
        for bad in ('untagged','foreign','duplicate','different_map','wrong_slot','day','overflow','mods'):
            with self.subTest(bad=bad):
                save=deepcopy(local)
                if bad=='untagged':
                    clear(save.army)
                if bad=='foreign':
                    save.army=Army(save.army.text().replace(self.meta['native'],'123412341234',1))
                if bad=='duplicate':
                    save.army.parts.append(next(p for p in save.army.parts if p.startswith('{Tags "jc_')))
                if bad=='different_map':
                    save.info['mapPoints']='{{name elsewhere}}'
                if bad=='wrong_slot':
                    save.path=self.guest.path
                if bad=='day':
                    save.info['playedGames']='2'
                if bad=='overflow':
                    save.info['seed']='4294967296'
                if bad=='mods':
                    save.info['mods']='"wrong:0"'
                with self.assertRaises(ValueError):
                    read_state(self.state,save)
                self.assertEqual(self.state.read_bytes(),original)

    def test_sandbox_import_verifies_lobby_and_never_replaces_export(self):
        prepare_slot(self.host,self.joint)
        local=Save(self.host.path)
        (self.root/'profiles/123/campaign').mkdir(parents=True)
        exported=export_test(self.root,'123',local)
        name=exported.info['name'].strip('"')
        info=dict(exported.info,seed='2741')
        exported.write(self.root,name,info,exported.army).replace(exported.path)
        self.assertIsNone(live_copy(exported,self.state,local))
        self.assertEqual(json.loads(self.state.read_text())['lobby_seed'],'2741')
        info.update(playedGames='1',mp='425')
        exported.write(self.root,name,info,exported.army).replace(exported.path)
        untouched=exported.path.read_bytes()
        actual=live_copy(exported,self.state,local)
        self.assertEqual(actual.path,exported.path)
        self.assertEqual(exported.path.read_bytes(),untouched)
        self.assertEqual(Save(local.path).info['mp'],'425')
        self.assertEqual(Save(local.path).info['name'],'"Host"')
        info['seed']='455'
        exported.write(self.root,name,info,exported.army).replace(exported.path)
        with self.assertRaisesRegex(ValueError,'seed'):
            live_copy(exported,self.state,local)
