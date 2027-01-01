"""Round-trip checks for multi-commander save files, budgets and seat identity."""
from copy import copy
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json

import debrief
import test_conquest
from capacity import host_warning, online_rules, validate_party, display_points, resource_share
from client import (campaign_size, client_path, host_budget, host_roster, initial_grant,
                    save_host_budget, sync_slot)
from conquest import Army, MID, RESOURCES, Save, join_party, ownership, read_state, refs, split
from slots import active, atomic_json, prepare_slot, publish_new, restore, verify_prepared


class PartyCampaignTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(prefix='jc-party-')
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.out=self.root/'out'
        fixture=test_conquest.TestCommand()
        fixture.root=self.root
        self.host=fixture.fixture('usa',7)
        self.host.info['name']='"usa"'
        self.rules=dict(economy=dict(total=550,caps=[60,80,100,120,140],special=50),
                        factions={'usa':dict(units={'usa_tank':dict(cp=15),'scout':dict(cp=3)})})

    def party(self,count):
        crew=[]
        for i in range(count):
            player=copy(self.host)
            player.info=dict(self.host.info,unlockedResearch='{"tech_%d"}'%i,mp=str(50+i))
            player.army=Army(self.host.army.text().replace('"ammo"',f'"ammo_{i}"')
                              .replace('"reserve"',f'"reserve_{i}"'))
            crew.append(Save(player.write(self.root,f'Crew {count} Commander {i}',player.info,player.army)))
        return crew

    def test_display_only_compaction(self):
        rules=online_rules(self.rules,3)
        cap=rules['economy']['caps'][1]
        self.assertEqual(display_points(cap),'27')
        self.assertEqual(cap,27)
        self.assertEqual(display_points('95.125000'),'95.125')
        self.assertEqual(display_points('0.999999'),'0.99')
        self.assertEqual(display_points('?'),'?')

    def join(self,crew,grant=None,native=True):
        return join_party(crew[0],crew[1:],self.out,rules=self.rules,
                          revisions=[g.digest for g in crew[1:]],grant=grant,native=native)

    def test_party_cp_and_rounded_budget(self):
        for n in (3,4):
            with self.subTest(count=n):
                out=self.out/str(n)
                self.assertIsNone(campaign_size(self.host,out))
                grant=initial_grant(self.host,out,commanders=n)
                self.assertEqual(campaign_size(self.host,out),n)
                with self.assertRaisesRegex(ValueError,'allocated'):
                    initial_grant(self.host,out,commanders=2)
                host=host_budget(self.host,grant,out)
                self.assertFalse(host_warning(self.host,self.rules,grant))
                self.assertEqual(Decimal(host_roster(host,grant).info['rp']),7)
                names=set()
                for i in range(1,n):
                    base=copy(self.host)
                    base.commander=i
                    slot=sync_slot(base,out/'client',out/'backup',rules=dict(self.rules,economy=dict(start={})),grant=grant)
                    self.assertEqual(slot.path,client_path(base,out/'client'))
                    self.assertNotIn('commanders',slot.info)
                    self.assertEqual(slot.info['mp'],grant['mp'])
                    names.add(slot.path)
                self.assertEqual(len(names),n-1)
                shares={3:['64','234','3','1'],4:['48','175','2','1']}[n]
                self.assertEqual([grant[k] for k in RESOURCES],shares)
                self.assertEqual([host.info[k] for k in RESOURCES],shares)
                self.assertEqual(initial_grant(self.host,out,commanders=n),grant)
                rules=online_rules(self.rules,n)
                self.assertEqual(online_rules(rules),rules)
                self.assertEqual(rules['economy']['total'],{3:184,4:138}[n])
                self.assertEqual(rules['economy']['caps'][0],60/n)
                guests=[copy(host) for _ in range(n-1)]
                validate_party(host,guests,rules)
                guests[-1].army=host.army.combine(host.army)
                with self.assertRaisesRegex(ValueError,f'P{n} stage I'):
                    validate_party(host,guests,rules)

    def test_three_and_four_player_round(self):
        for n in (3,4):
            with self.subTest(count=n):
                crew=self.party(n)
                path=self.join(crew)
                state=path.with_name('commanders.json')
                battle=Save(path)
                self.assertEqual(len(refs(battle.army.text())),n*3)
                self.assertEqual(len(set(MID.findall(battle.army.text()))),n*3)
                battle.army.rows.reverse()
                battle.info['playedGames']='1'
                for k in RESOURCES:
                    battle.info[k]=str(Decimal(battle.info[k])+1)
                meta=read_state(state,battle)
                self.assertEqual(meta['commanders'],n)
                self.assertEqual(meta['revisions'],[g.digest for g in crew[1:]])
                self.assertEqual(meta['plan'],[[stage]+[1]*n for stage in (1,2)])
                self.assertEqual(ownership(meta,battle.army),[i for i in reversed(range(n)) for _ in range(2)])
                returned=list(map(Save,split(battle,state,self.out,[])))
                self.assertEqual(len(returned),n)
                for i,(p,old) in enumerate(zip(returned,crew)):
                    self.assertEqual(p.info['unlockedResearch'],old.info['unlockedResearch'])
                    self.assertEqual(p.files,self.host.files)
                    self.assertIn(f'"ammo_{i}"',p.army.text())
                    self.assertIn(f'"reserve_{i}"',p.army.text())
                    self.assertNotIn('jc_',p.army.text())
                    self.assertEqual(sorted(stage for _,stage,_ in p.army.rows),[0,1,2,6])
                    for k in RESOURCES:
                        self.assertEqual(Decimal(p.info[k]),Decimal(old.info[k])+1)
                second=Save(self.join(returned))
                self.assertTrue(all(Decimal(second.info[k])==Decimal(battle.info[k])+n-1 for k in RESOURCES))

    def test_three_seats_can_spend_each_whole_research_point(self):
        originals=self.party(3)
        for initial in (0,1,2):
            with self.subTest(initial=initial):
                crew=originals.copy()
                crew[0].info['rp']=str(initial)
                grant=initial_grant(crew[0],self.out/str(initial),commanders=3)
                for guest in crew[1:]:
                    guest.info['rp']=grant['rp']
                spent=0
                for day in range(1,5):
                    path=self.join(crew,grant)
                    grant=None
                    battle=Save(path)
                    battle.info['playedGames']=str(int(battle.info['playedGames'])+1)
                    battle.info['rp']=str(Decimal(battle.info['rp'])+1)
                    returned=split(battle,path.with_name('commanders.json'),self.out,[])
                    crew=list(map(Save,returned))
                    rp=[Decimal(p.info['rp']) for p in crew]
                    expected=int(initial>0)+day
                    self.assertEqual(rp,[expected,expected-spent,expected])
                    # A guest researches independently before the next battle.
                    crew[1].info['rp']=str(rp[1]-1)
                    spent+=1

    def test_split_rounds_up_only_when_needed(self):
        for count in (2,3,4):
            for total,expected in [('0',0),('0.000001',1),('1',1),(count,1),
                                   (Decimal(count)+Decimal('0.001'),2),(7*count,7)]:
                self.assertEqual(resource_share(total,count),expected)
            for total in ('NaN','Infinity','-1'):
                with self.assertRaises(ValueError):
                    resource_share(total,count)

    def test_legacy_grant_and_private_spending_survive_reopening(self):
        from client import _share_path
        legacy=dict(mp='95.125',ap='350',rp='3.5',sp='0.5')
        atomic_json(_share_path(self.host,self.out,self.host.path.parent),legacy)
        self.assertEqual(initial_grant(self.host,self.out),legacy)
        draft=host_budget(self.host,legacy,self.out)
        self.assertEqual(Decimal(draft.info['mp']),Decimal('95.125'))
        draft.info['mp']='32.75'
        save_host_budget(draft,legacy,self.out)
        self.assertEqual(host_budget(self.host,legacy,self.out).info['mp'],'32.75')

    def test_missed_lobby_with_only_last_ally_surviving_preserves_party(self):
        for count in (3,4):
            with self.subTest(count=count):
                crew=self.party(count)
                joint=self.join(crew)
                local=prepare_slot(crew[0],joint)
                survivors=local.army.subset([None]*(len(local.army.rows)-1)+[2])
                info=dict(local.info,seed='3800000001',playedGames='1')
                local.write(self.out,local.path.stem,info,survivors).replace(local.path)
                battle=Save(local.path)
                state=active(battle,self.out)
                self.assertEqual(state,joint.with_name('commanders.json'))
                self.assertEqual(campaign_size(battle,self.out),count)
                self.assertEqual(ownership(read_state(state,battle),battle.army),[count-1])
                paths=split(battle,state,self.out,[])
                self.assertEqual([Save(p).info['seed'] for p in paths],[self.host.info['seed']]*count)

    def test_first_publication_undo_and_lobby_seed(self):
        crew=self.party(4)
        staged=self.out/'Campaigns'/'123'
        staged.mkdir(parents=True)
        host=Save(crew[0].write(staged,'Four',crew[0].info,crew[0].army))
        grant=initial_grant(host,self.out,commanders=4)
        draft=host_budget(host,grant,self.out)
        draft.info['mp']='3'
        save_host_budget(draft,grant,self.out)
        crew[0]=host_roster(draft,grant)
        joint=self.join(crew,grant)
        state=joint.with_name('commanders.json')
        target=self.root/'profiles'/'123'/'campaign'/'four.sav'
        combined=publish_new(host,joint,target)
        self.assertEqual(Decimal(combined.info['mp']),3+51+52+53)
        restored=restore(combined,state)
        self.assertEqual(initial_grant(restored,self.out,commanders=4),grant)
        self.assertEqual(host_budget(restored,grant,self.out).info['mp'],'3')
        joint=self.join(crew,grant)
        combined=prepare_slot(restored,joint)
        state=joint.with_name('commanders.json')
        combined.write(self.root,'Four',dict(combined.info,seed='7878'),combined.army).replace(target)
        lobby=Save(target)
        self.assertTrue(verify_prepared(lobby,state))
        self.assertEqual(campaign_size(lobby,self.out),4)
        lobby.info['playedGames']='1'
        results=split(lobby,state,self.out,[])
        saved=Save(results[0])
        saved.write(self.root,'Four',saved.info,saved.army).replace(target)
        state.with_name('returned.txt').write_text(str(results[1]))
        self.assertIsNone(initial_grant(Save(target),self.out,commanders=4))
        self.assertEqual(campaign_size(Save(target),self.out),4)

    def test_fourth_owner_and_invalid_seat(self):
        path=self.join(self.party(4),native=False)
        state=path.with_name('commanders.json')
        result=Save(path)
        result.info['playedGames']='1'
        result.army.rows.append(('scout',2,' 0x80ff'))
        result.army.parts.append('{Human "unknown" 0x80ff}')
        with self.assertRaisesRegex(ValueError,'Assign'):
            split(result,state,self.out,[4])
        paths=split(result,state,self.out,[3])
        self.assertIn('unknown',Save(paths[3]).army.text())
        meta=json.loads(state.read_text())
        meta['roster'][0][3]=4
        atomic_json(state,meta)
        with self.assertRaisesRegex(ValueError,'assignments'):
            split(result,state,self.out,[3])

    def test_interrupted_last_save_keeps_merged_source_and_no_partial_exports(self):
        path=self.join(self.party(4))
        state=path.with_name('commanders.json')
        result=Save(path)
        result.info['playedGames']='1'
        write=result.write
        def fail_last(folder,name,info,army):
            output=write(folder,name,info,army)
            if name.startswith('P4 '):
                raise OSError('simulated interruption')
            return output
        with patch.object(result,'write',side_effect=fail_last), self.assertRaisesRegex(OSError,'interruption'):
            split(result,state,self.out,[])
        self.assertFalse(list(self.out.glob('Round *')))
        self.assertEqual(Save(path).digest,result.digest)
        self.assertEqual(len(split(result,state,self.out,[])),4)

    def test_controller_evidence_routes_new_equipment_to_fourth_reserve(self):
        crew=self.party(4)
        path=self.join(crew)
        state=path.with_name('commanders.json')
        result=Save(path)
        result.info['playedGames']='1'
        result.info['mp']=str(Decimal(result.info['mp'])+40)
        # Two deployed squads temporarily crew P4's capture. P1 also
        # receives two unclaimed guns, both of the same model.
        for name,stage,ids in result.army.rows[:4]:
            if name=='scout':
                result.army.parts.append(f'{{Link {next(iter(refs(ids)))} {{0xf045 "gunner"}}}}')
        result.army.rows.append(('captured',0,' 0xf045'))
        result.army.parts.append('{Entity "captured" 0xf045 {MID 880}}')
        for key in ('0xf046','0xf047'):
            result.army.rows.append(('gun',0,' '+key))
            result.army.parts.append(f'{{Entity "gun" {key}}}')
        result=Save(result.write(self.root,path.stem,result.info,result.army))
        meta=read_state(state,result)
        atomic_json(state.with_name('control.json'),dict(digest=result.digest,round=meta['native'],
                                                        owners={'0xf045':3,'0xf012':4}))
        self.assertEqual(read_state(state,result)['controllers'],{'0xf045':3})
        returned=[Save(p) for p in split(result,state,self.out,[])]
        self.assertEqual([i for i,p in enumerate(returned) if 'captured' in p.army.text()],[3])
        self.assertIn(('captured',0,' 0xf045'),returned[3].army.rows)
        reports=[debrief.host_report(meta,returned[0])]
        reports.extend(debrief.report(old.info,old.army,new) for old,new in zip(crew[1:],returned[1:]))
        self.assertEqual([r.captures for r in reports],[(('gun',2),),(),(),(('captured',1),)])
        self.assertEqual([r.gains['mp'] for r in reports],['10']*4)
        for saved in returned:
            self.assertIn(('scout',2),[r[:2] for r in saved.army.rows])
            self.assertNotIn('"gunner"',saved.army.text())
            self.assertIn('"driver"',saved.army.text())
