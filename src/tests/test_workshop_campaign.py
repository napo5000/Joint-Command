"""Opt-in Workshop integration. Only write to disposable campaign slots."""
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch
import os

import manager
from army_builder import Builder
from campaign_setup import create
from capacity import validate_party
from catalog import Resources, digest
from client import host_budget, host_roster, initial_grant, sync_slot
from conquest import RESOURCES, Save, join_party, read_state, split
from joint_orders import intact
from mod_stack import entries, save_stack
from operation import campaign_mods
from session import campaign, decode, frame, unpack
from slots import publish_new, verify_prepared


@skipUnless(os.environ.get('JC_PARSER_GAME_ROOT'),'requires local game and Workshop examples')
class WorkshopCampaignTests(TestCase):
    def round_trip(self,mod,sides,enemy,region,*,addons=(),picks=None):
        game=Path(os.environ['JC_PARSER_GAME_ROOT'])
        home=Path(self.enterContext(TemporaryDirectory()))
        profile=home/'profiles/1'
        profile.mkdir(parents=True)
        mods=(mod,*addons)
        activation=' '.join(f'"mod_{item}:12345"' for item in mods)
        (profile/'options.set').write_text('{mods '+activation+'}')
        (home/'log').mkdir()
        (home/'log/game.log').write_text('GATES OF HELL - v1.069.0')
        out=home/'out'
        files=Resources(game,campaign_mods(home,'1'),menu='create')
        self.addCleanup(files.close)
        host=create(home,out,files,'1','Workshop',sides[0],enemy,'very_high','normal',region=region)
        app=SimpleNamespace(party_size=len(sides),rules_key=None,resources=None)
        with patch.object(manager,'game_root',return_value=game):
            manager.Manager.load_rules(app,host)
        self.addCleanup(app.resources.close)
        self.assertIn('gameplay',app.rules)
        self.assertTrue(set(sides)<=app.rules['factions'].keys())
        wire=decode(frame(dict(campaign(host),catalog=app.rules))[4:])
        self.assertEqual(digest(wire['catalog']),app.rules_id)
        grant=initial_grant(host,out,commanders=len(sides))
        peers=[]
        for seat,side in enumerate(sides):
            if seat==0:
                player=host_budget(host,grant,out)
            else:
                incoming=unpack(wire)
                incoming.commander=seat
                player=sync_slot(incoming,home/f'client{seat}',home/'backups',
                                 faction=side,rules=wire['catalog'],grant=grant)
            b=Builder(player,app.rules)
            # Use a real affordable unit, even when an army needs research
            # before its first recruitment.
            choices=[]
            for name,u in b.units.items():
                if picks and name!=picks[seat]:
                    continue
                if 'sp' in u or not u['crew'] or u['cp']>b.economy['caps'][0] or 2*Decimal(u['mp'])>Decimal(b.info['mp']):
                    continue
                try:
                    path,cost=b.research_plan([name,'reinforcement_stage_2'])
                except ValueError:
                    continue
                if cost<=Decimal(b.info['rp']):
                    choices.append((cost==0,name,path))
            self.assertTrue(choices,side)
            _,name,path=min(choices)
            if path:
                b.research(path)
            b.recruit(name,1)
            b.recruit(name,2)
            b.validate()
            peers.append(b.draft)
        path=join_party(host_roster(peers[0],grant),peers[1:],out,rules=app.rules,
                        revisions=[p.digest for p in peers[1:]],grant=grant,native=True)
        target=profile/'campaign'/host.path.name
        prepared=publish_new(host,path,target)
        state=path.with_name('commanders.json')
        required=['mod_'+item for item in reversed(mods)]
        self.assertEqual(entries(prepared.info['mods']),required)
        self.assertNotIn(':12345',prepared.info['mods'])
        # Exercise the game-facing slot and GoH's co-op lobby rewrite, not
        # just the original Joint Command export.
        info=dict(prepared.info,mods=save_stack(prepared.info['mods']),
                  seed=str(int(prepared.info['seed']) ^ 1))
        prepared.write(out,'Workshop',info,prepared.army).replace(target)
        battle=Save(target)
        self.assertTrue(verify_prepared(battle,state))
        battle.info['playedGames']='1'
        rewards={key:500 if key=='mp' else 1 for key in RESOURCES}
        for key,reward in rewards.items():
            battle.info[key]=str(Decimal(battle.info[key])+len(sides)*reward)
        meta=read_state(state,battle)
        self.assertTrue(intact(battle.army,meta['roster'],meta['native']))
        battle.army.rows.reverse()
        results=list(map(Save,split(battle,state,out,[])))
        self.assertEqual([s.info['army'] for s in results],sides)
        for before,after in zip(peers,results,strict=True):
            self.assertEqual(after.info['mods'],host.info['mods'])
            self.assertEqual(before.info.get('unlockedResearch'),after.info.get('unlockedResearch'))
            self.assertCountEqual([r[:2] for r in before.army.rows],[r[:2] for r in after.army.rows])
            for key,reward in rewards.items():
                self.assertEqual(Decimal(before.info[key])+reward,Decimal(after.info[key]))
        if 'jap' in sides:
            # A MACE officer costs more than a four-way starting share.
            seat=sides.index('jap')
            b=Builder(results[seat],app.rules)
            used=b.used(1)
            b.recruit('single_officer(jap)',1)
            self.assertEqual(b.used(1),used-5)
            results[seat]=b.draft
            validate_party(results[0],results[1:],app.rules)
        return app

    def test_mace(self):
        self.round_trip('2905667604',['ger','jap','fin','usa'],'rus','ostfront')

    def test_code_x_and_ai_overhaul(self):
        from operation import settings,missions
        from campaign_layout import CreationView
        workshop=Path(os.environ['JC_PARSER_GAME_ROOT']).parents[1]/'workshop/content/400750'
        required=['2897299509','3261086933','3636883799']
        if not all((workshop/mod/'mod.info').is_file() for mod in required):
            self.skipTest('requires West 81, Code:X and Code:X AI Overhaul')
        for region,pools in [('europe',{'europe':14}),
                             ('europe_expanded',{'europe':14,'ostfront':31,'europe_expanded':45,
                                                 'europe_expanded_dlc':127,'asia':56})]:
            with self.subTest(region=region):
                mods=required if len(pools)>1 else required[:2]
                app=self.round_trip(mods[0],['nato','rusa','ukr','sov'],'rusa',region,addons=mods[1:])
                self.assertNotIn('conversion',app.rules)
                self.assertEqual(set(app.rules['factions']),{'nato','ukr','prc','csa','sov','rusa'})
                faction=app.rules['factions']['rusa']
                starters=[(key,u['mp']) for key,u in faction['units'].items()
                          if key not in faction['tech'] and 'sp' not in u]
                self.assertEqual(starters[:7],[
                    ('lud_22_1(rusa)','54.6'),('rus_22_5(rusa)','56'),('rus_22_1(rusa)','50'),
                    ('2329_vaz','125'),('toyota_hilux_mod','145'),
                    ('squad_lud_bmp1_2022(rusa)','280'),('rus_manpad_operator(rusa)','35')])
                self.assertNotIn('squad_lud_mtlb_2022(rusa)',faction['units'])
                for army in ('nato','ukr','prc'):
                    self.assertEqual(app.rules['factions'][army]['skipped'],[])
                with self.subTest(menu=region):
                    files=Resources(Path(os.environ['JC_PARSER_GAME_ROOT']),app.resources.mods,menu='create')
                    self.addCleanup(files.close)
                    regions,_,paths=settings(files)
                    self.assertEqual(set(regions),set(pools))
                    self.assertEqual({r:len(missions(files,paths[r])) for r in regions},pools)
                    self.assertTrue(CreationView(files).centered)

    def test_multiplayer_only_mod_rejected_before_campaign_creation(self):
        from operation import settings
        game=Path(os.environ['JC_PARSER_GAME_ROOT'])
        home=Path(self.enterContext(TemporaryDirectory()))
        (home/'profiles/1').mkdir(parents=True)
        files=Resources(game,'"mod_3865760019:0"',menu='create')
        self.addCleanup(files.close)
        error='This mod doesn\u2019t support Conquest'
        with self.assertRaisesRegex(ValueError,error):
            settings(files)
        with self.assertRaisesRegex(ValueError,error):
            create(home,home/'out',files,'1','Test','union','confed','standard','normal')
        self.assertFalse((home/'out').exists())
        self.assertFalse(hasattr(files,'conversion_pack'))

    def test_previous_conversion_cleanup_protects_user_files(self):
        from conversion import install,remove,_source_id
        from operation import check_mods
        from io import BytesIO
        from zipfile import ZipFile
        blob=BytesIO()
        with ZipFile(blob,'w') as package:
            package.comment=_source_id('"mod_3865760019:0"')
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            install(root,blob.getvalue())
            folder=root/'mods/JointCommandConquest'
            profile=root/'profiles/1'
            profile.mkdir(parents=True)
            options=profile/'options.set'
            options.write_text('{mods "mod_3865760019:1" "JointCommandConquest:0"}')
            self.assertEqual(campaign_mods(root,'1',root),'"mod_3865760019:0"')
            check_mods(root,'1','"mod_3865760019:0"',root)
            options.write_text('{mods "mod_123:1" "JointCommandConquest:0"}')
            with self.assertRaisesRegex(ValueError,'Disable JointCommandConquest'):
                campaign_mods(root,'1',root)
            options.write_text('{mods "JointCommandConquest:0" "mod_3865760019:1"}')
            with self.assertRaisesRegex(ValueError,'last'):
                campaign_mods(root,'1',root)
            extra=folder/'custom.txt'
            extra.write_text('protected')
            with self.assertRaisesRegex(ValueError,'untouched'):
                install(root,b'changed')
            with self.assertRaisesRegex(ValueError,'untouched'):
                remove(root)
            extra.unlink()
            remove(root)
            self.assertFalse(folder.exists())

    def test_infantry_rebalanced(self):
        from specifications import SoldierStats
        app=self.round_trip('2905667604',['ger','fin'],'rus','ostfront',
                            addons=('3728547582',),picks=('panzer1b','ft17_mg_fin'))
        self.assertFalse(app.resources.mod_notice)
        german=app.rules['factions']['ger']['units']
        self.assertEqual(german['panzer1b']['cp'],12)
        self.assertEqual(app.rules['factions']['fin']['units']['ft17_mg_fin']['cp'],12)
        self.assertEqual(german['dicker_max']['cp'],64)
        self.assertEqual(german['dicker_max']['crew'][0],'mp/ger/late/tankman_pzjag')
        for name,mp,cp in [('m18_hellcat_late','660',56),('us_m18_blackcat','760',56),
                           ('us_m4a3e8_thundervii','760',48)]:
            unit=app.rules['factions']['usa']['units'][name]
            self.assertEqual((unit['mp'],unit['cp']),(mp,cp))
            self.assertEqual(len(unit['crew']),5)
        stats=SoldierStats(app.resources)
        for breed,target in [('tankman',4),('antitank_m20',2)]:
            data=app.resources.read('set/breed/mp/usa/mid/'+breed+'.set').decode('latin1')
            self.assertEqual(stats.veterancy(data),f'0 (0.0 / {target}.0 XP)')
            if breed=='antitank_m20':
                self.assertIn(('  Stealth','',''),stats.rows(data,data,set()))

        # The vehicle price is available even without separate crew prices.
        from conquest import Army
        captured=Army()
        captured.rows=[('m18_hellcat_late',0,' 0x8001')]
        captured.parts=['{Entity "m18_hellcat_late" 0x8001 {MID 1}}']
        player=SimpleNamespace(army=captured,info=dict(army='usa',unlockedResearch='{"reinforcement_stage_5"}'))
        b=Builder(player,app.rules)
        with self.assertRaisesRegex(ValueError,'Stage CP'):
            b.move(0,1)
        b.move(0,5)
        self.assertEqual(b.used(5),56)
        self.assertEqual(b.refund(0),Decimal(660)*Decimal(b.economy['sell']))

    def test_valour(self):
        app=self.round_trip('2537987794',['fra','frabri','usaf'],'ger','west')
        self.assertEqual(app.faction_labels['fra'],'France')
        self.assertIn('single_medic(fra)',app.resources.names())

    def test_domino(self):
        app=self.round_trip('3665969499',['sov','prc'],'csa','europe')
        self.assertEqual(set(app.rules['factions']),{'sov','prc','pol','csa'})
