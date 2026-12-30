import unittest
from unittest.mock import patch
import manager as m
from lobby_overlay import lobby_status
import test_conquest
from client import sync_slot
from session import campaign, unpack
from conquest import Save, RESOURCES


class ClientTests(unittest.TestCase):
    def setUp(self):
        f=test_conquest.TestCommand()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.root=f.root
        self.host=Save(f.host.write(self.root,'Host',f.host.info,f.host.army))
        self.source=Save(f.guest.write(self.root,'Solo',f.guest.info,f.guest.army))
        self.folder=self.root/'profiles'/'123'/'campaign'
        self.backups=self.root/'backup'

    def test_manual_host_budget_before_connection(self):
        from decimal import Decimal
        from conquest import Army
        from army_builder import Builder
        from client import host_budget, initial_grant
        with patch.multiple(m,HOME=self.root,OUT=self.root/'out'), patch.object(m,'game_started',return_value=None), \
                patch.object(m.Planner,'state'), patch.object(m.Planner,'focus_force'):
            app=m.Manager()
            app.withdraw()
            self.addCleanup(app.shutdown)
            info=dict(self.host.info,army='ger',enemyArmy='rus',resources='1',mp='900',rp='6',ap='1000',sp='3')
            base=Save(self.host.write(self.root,'Starting',info,Army()))
            app.load_rules(base)
            model=Builder(base,app.rules)
            rifle='squad_sicherung_con(ger)'
            model.recruit(rifle,1)
            app.local=Save(base.write(self.root,'Campaign',model.info,model.army))
            original=app.local
            app.unsaved_path=original.path
            app.open_host_planner()
            self.assertFalse(app.net.connected)
            b=app.planner.model
            self.assertEqual([Decimal(b.info[k]) for k in RESOURCES],[376,500,3,Decimal('1.5')])
            self.assertEqual(b.economy['total'],275)
            b.recruit(rifle,1)
            with self.assertRaisesRegex(ValueError,'Stage CP'):
                b.recruit(rifle,1)
            self.assertEqual(b.used(1),22)
            self.assertEqual(Decimal(b.info['mp']),302)
            app.finish_planning(app.planner,True)
            self.assertEqual(Save(original.path).digest,original.digest)
            self.assertEqual(Decimal(app.local.info['mp']),752)
            self.assertEqual(Decimal(initial_grant(original,m.OUT)['mp']),450)
            self.assertEqual(Decimal(host_budget(original,app.grant,m.OUT).info['mp']),302)
            app.open_host_planner()
            b=app.planner.model
            for _ in range(4):
                b.recruit(rifle,0)
            with self.assertRaisesRegex(ValueError,'Not enough MP'):
                b.recruit(rifle,0)
            self.assertEqual(Decimal(b.info['mp']),6)
            app.finish_planning(app.planner,False)
            self.assertIsNone(app.host_confirmed)
            self.assertEqual(Save(original.path).digest,original.digest)

    def test_ally_can_build_and_resume_the_same_nation_as_the_ai(self):
        host=unpack(campaign(self.host))
        nation=host.info['enemyArmy']
        rules={'factions':{nation:{}},'economy':{'start':{}}}
        player=sync_slot(host,self.folder,self.backups,faction=nation,rules=rules)
        self.assertEqual(player.info['army'],nation)
        host.info['playedGames']='1'
        resumed=sync_slot(host,self.folder,self.backups,rules=rules)
        self.assertEqual(resumed.info['army'],nation)
        self.assertEqual(resumed.info['playedGames'],'1')

    def test_new_faction_and_resync(self):
        host=unpack(campaign(self.host))
        host.info.update(playedGames='12',seed='999',region='west')
        slot=sync_slot(host,self.folder,self.backups,faction='eng')
        self.assertEqual(slot.info['army'],'eng')
        self.assertNotIn('unlockedResearch',slot.info)
        self.assertFalse(slot.army.rows)
        info=dict(slot.info,unlockedResearch='{"eng_tech"}',mp='123')
        edited=slot.write(self.root,slot.path.stem,info,self.source.army)
        edited.replace(slot.path)
        slot=Save(slot.path)
        host.info.update(playedGames='13',ap='55',mapPoints='{new}')
        host.files['point_1_2']=b'next map'
        updated=sync_slot(host,self.folder,self.backups,sending=True)
        self.assertEqual(updated.path,slot.path)
        self.assertEqual(updated.files,host.files)
        for k in ('playedGames','seed','mapPoints','region'):
            self.assertEqual(updated.info[k],host.info[k])
        for k in (*RESOURCES,'army','unlockedResearch'):
            self.assertEqual(updated.info[k],slot.info[k])
        self.assertEqual(updated.army.text(),self.source.army.text())
        self.assertEqual(Save(self.source.path).digest,self.source.digest)
        self.assertTrue((self.backups/(slot.digest+'.sav')).exists())
        host.info['playedGames']='12'
        with self.assertRaisesRegex(ValueError,'behind'):
            sync_slot(host,self.folder,self.backups)
        self.assertEqual(Save(slot.path).digest,updated.digest)

    def test_new_client_round(self):
        self.folder.parent.mkdir(parents=True)
        self.enterContext(patch.object(m.native_runtime,'available',return_value=False))
        self.enterContext(patch.object(m,'game_windows',return_value=[]))
        with patch.multiple(m,HOME=self.root,OUT=self.root/'out'), patch.object(m,'game',return_value=True), patch.object(m,'persona',return_value='Ally'), patch.object(m.native_bridge,'Launch') as launch:
            host=m.Manager()
            host.withdraw()
            self.addCleanup(host.shutdown)
            # Use a catalogued host squad so the online CP checks run on both armies.
            from army_builder import Builder
            from client import planning_save
            host.load_rules(self.host)
            roster=Builder(planning_save(self.host,rules=host.rules),host.rules)
            roster.recruit('single_officer(usa)',1)
            staged=self.host.write(self.root,'Match',dict(self.host.info,mp='1200'),roster.army)
            self.host=Save(staged)
            host.local=self.host
            guest=m.Manager()
            guest.withdraw()
            self.addCleanup(guest.shutdown)
            def press(parent, text):
                def buttons(widget):
                    for child in widget.winfo_children():
                        if isinstance(child,m.tk.Button) and child['text']==text:
                            yield child
                        yield from buttons(child)
                button, = buttons(parent)
                button.invoke()
                self.assertFalse(getattr(parent,'error',''))
            press(guest,'Join')
            self.assertIsNone(guest.local)
            guest.code.set(host.net.host('127.0.0.1'))
            press(guest,'Connect')
            def receive(peer):
                peer.event(peer.net.events.get(timeout=5))
            receive(host)
            self.assertEqual(lobby_status(host),'Player is joining...')
            receive(guest)
            receive(guest)
            self.assertFalse(guest.last_sync)
            guest.factions={'Britain':'eng'}
            guest.faction.set('Britain')
            press(guest,'Build Army')
            receive(host)
            self.assertTrue(host.building)
            self.assertEqual(lobby_status(host),'Player is building army...')
            launch.assert_not_called()
            self.assertEqual(guest.local.info['mp'],'600')
            self.assertEqual(guest.local.info['rp'],'3.5')
            self.assertEqual(guest.planner.model.economy['caps'],[30,40,50,60,70])
            self.assertEqual(guest.planner.model.economy['total'],275)
            guest.planner.cancel()
            self.assertFalse(guest.sent)
            self.assertEqual(guest.local.info['army'],'eng')
            self.assertFalse(guest.local.army.rows)
            guest.auto_sync(1)
            guest.auto_sync(3)
            self.assertFalse(guest.sent)
            self.assertIn('stage I',guest.note)
            press(guest,'Build Army')
            receive(host)
            editor=guest.planner
            from types import SimpleNamespace
            def click(name):
                x,y,w,h,*_=next(hit for hit in editor.hits if hit[4]==name or hit[7]==('store',name))
                event=SimpleNamespace(x=editor.left+(x+w/2)*editor.scale,y=editor.top+(y+h/2)*editor.scale)
                editor.press(event)
                if guest.planner:
                    editor.drop(event)
            editor.query='squad_rear_echelon_early_con(eng)'
            editor.refresh()
            click(editor.query)
            click('Recruit')
            click('Exit')
            self.assertEqual(Save(guest.local.path).army.rows[0][1],0)
            self.assertFalse(guest.sent)
            press(guest,'Build Army')
            receive(host)
            editor=guest.planner
            click('Ready')
            self.assertIn('stage I',editor.notice)
            editor.selected='army',0
            editor.refresh()
            click('Deploy')
            click('Exit')
            self.assertIsNone(guest.planner)
            self.assertEqual(guest.local.army.rows[0][:2],('squad_rear_echelon_early_con(eng)',1))
            launch.assert_not_called()
            slot=guest.local
            info=dict(slot.info,ap='123',rp='3',mp='20')
            edited=slot.write(self.root,slot.path.stem,info,slot.army)
            edited.replace(slot.path)
            guest.auto_sync(4)
            guest.auto_sync(5)
            self.assertFalse(guest.sent)
            before=Save(slot.path).digest
            guest.auto_sync(6)
            self.assertFalse(guest.sent)
            def ready():
                nonlocal editor
                press(guest,'Build Army')
                receive(host)
                editor=guest.planner
                click('Ready')
                self.assertIsNone(guest.planner)
            ready()
            self.assertTrue(guest.sent,guest.error)
            self.assertEqual(Save(slot.path).digest,before)
            receive(host)
            self.assertTrue(host.last_sync)
            self.assertEqual(host.ally_name,'Ally')
            self.assertIn('automatic merge',lobby_status(host))
            def labels(widget):
                for child in widget.winfo_children():
                    if isinstance(child,m.tk.Label):
                        yield child['text']
                    yield from labels(child)
            self.assertIn('Ready',[text.strip() for text in labels(host)])
            self.assertFalse(guest.last_sync)
            guest.event(dict(kind='synced',snapshot='stale'))
            self.assertFalse(guest.last_sync)
            receive(guest)
            self.assertIn('Army received',guest.last_sync)
            self.assertEqual(host.other.info['ap'],'123')
            press(guest,'Build Army')
            receive(host)
            self.assertIsNone(host.other)
            self.assertEqual(lobby_status(host),'Player is building army...')
            self.assertNotIn('Ready',[text.strip() for text in labels(host)])
            self.assertIn('Building army',[text.strip() for text in labels(host)])
            editor=guest.planner
            click('Ready')
            receive(host)
            receive(guest)
            self.assertIn('Ready',[text.strip() for text in labels(host)])
            # Partial writes invalidate the previous roster but never go to the host.
            slot.path.write_bytes(b'incomplete')
            guest.auto_sync(7)
            receive(host)
            self.assertIsNone(host.other)
            guest.auto_sync(9)
            self.assertIn('retry',guest.error)
            self.assertFalse(guest.sent)
            edited=slot.write(self.root,slot.path.stem,dict(info,rp='4'),slot.army)
            edited.replace(slot.path)
            guest.auto_sync(10)
            edited=slot.write(self.root,slot.path.stem,dict(info,rp='5'),slot.army)
            edited.replace(slot.path)
            guest.auto_sync(11)
            guest.auto_sync(12)
            self.assertFalse(guest.sent)
            guest.auto_sync(13)
            self.assertFalse(guest.sent)
            ready()
            receive(host)
            self.assertEqual(host.other.info['rp'],'5')
            guest.event(dict(kind='synced',snapshot=guest.snapshot,revision=before))
            self.assertTrue(guest.syncing)
            receive(guest)
            self.assertFalse(guest.error)
            guest.auto_sync(16)
            self.assertIsNone(guest.sync_due)
            from detection import GameState
            session=(1,2,host.local.path.parent.parent.name)
            host.read_game=lambda:GameState(True,None,10,-1,session)
            host.prepare()
            receive(guest)
            self.assertEqual(Save(self.host.path).digest,self.host.digest)
            self.assertTrue(guest.preparing)
            receive(host)
            self.assertIn('Load',lobby_status(host))
            host.read_game=lambda:GameState(False,('Match',host.local.path),30,10,session)
            host.check_reload()
            receive(guest)
            self.assertIn('Steam',guest.ready)
            self.assertIn('Stage 1 +1',lobby_status(host))
            host.auto_sync(17)
            host.auto_sync(20)
            self.assertEqual(host.other.info['rp'],'5')
            battle=Save(self.host.path)
            self.assertEqual(battle.info['ap'],'473')
            battle.info.update(playedGames='1',ap='493')
            changed=battle.write(self.folder,'Match',battle.info,battle.army)
            changed.replace(self.host.path)
            host.returned=m.pending(self.root)
            host.recover()
            receive(guest)
            receive(host)
            self.assertIn('Battle saved',host.last_sync)
            self.assertIn('Battle saved',guest.last_sync)
            self.assertEqual(guest.local.info['ap'],'133')
            self.assertEqual(host.local.info['ap'],'360')
            self.assertEqual(guest.local.info['playedGames'],'1')
            self.assertEqual(guest.local.path,slot.path)
            host.auto_sync(22)
            host.auto_sync(24)
            receive(guest)
            self.assertIsNone(guest.grant)
            guest.auto_sync(25)
            guest.auto_sync(27)
            self.assertFalse(guest.sent)
            ready()
            receive(host)
            self.assertEqual(host.other.info['ap'],'133')
            receive(guest)
            updated=host.local.write(self.folder,'Match',dict(host.local.info,mp='432'),host.local.army)
            updated.replace(host.local.path)
            host.auto_sync(28)
            host.auto_sync(30)
            self.assertIsNone(host.other)
            receive(guest)
            self.assertEqual(guest.other.info['mp'],'432')
            guest.auto_sync(31)
            guest.auto_sync(33)
            self.assertFalse(guest.sent)
            ready()
            receive(host)
            receive(guest)
            self.assertEqual(host.other.info['ap'],'133')
            confirmed=guest.last_sync
            self.assertIn('Army received',confirmed)
            guest.event(dict(kind='sync_error',reason='Campaign changed'))
            self.assertEqual(guest.last_sync,confirmed)
            self.assertIn('Campaign changed',guest.error)
            self.assertFalse(guest.sent)
