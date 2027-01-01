"""Exercise the multi-seat lobby using disposable campaigns and mock invitations."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import manager as m
import peer_card


def controls(parent,kind):
    for child in parent.winfo_children():
        if isinstance(child,kind):
            yield child
        yield from controls(child,kind)


class PartyLobbyTests(TestCase):
    def setUp(self):
        home=Path(self.enterContext(TemporaryDirectory()))
        (home/'profiles/123/campaign').mkdir(parents=True)
        (home/'log').mkdir()
        (home/'log/game.log').write_text('[00:00:04] Product: CALL TO ARMS - GATES OF HELL - v1.069.0 - standard x64\n')
        self.enterContext(patch.multiple(m,HOME=home,OUT=home/'out'))
        self.enterContext(patch.object(m,'game_started',return_value=None))
        self.enterContext(patch.object(m,'game_windows',return_value=[]))
        self.enterContext(patch('goh_ui.ui_sound'))
        self.internet=self.enterContext(patch.object(m.Session,'internet',side_effect=['shared','resumed']))
        self.app=m.Manager()
        self.app.withdraw()
        self.addCleanup(self.app.shutdown)

    def create(self,n):
        app=self.app
        app.campaign_dialog()
        dialog=app.campaign_page
        dialog.actions['commanders',n][-1]()
        dialog.actions['continue'][-1]()
        self.assertFalse(dialog.notice)
        self.assertFalse(app.error)
        self.assertEqual(app.party_size,n)

    def buttons(self,name):
        return [b for b in controls(self.app.canvas,m.tk.Button) if b['text']==name]

    def report(self):
        return SimpleNamespace(number=1,survivors=2,before=None,after=dict(soldiers=2,equipment=1,xp='0',ranks={}),
                               gains=dict.fromkeys(peer_card.resource_keys(self.app.rules),'3'),captures=[],changes=[])

    def test_invitations_and_resume(self):
        app=self.app
        self.create(4)
        self.internet.assert_called_once()
        self.assertEqual(app.invite,'shared')
        self.assertIn('same code',app.invite_notice['text'])
        with patch.object(app,'clipboard_clear'),patch.object(app,'clipboard_append') as copy:
            button,=self.buttons('Copy code')
            for _ in range(3):
                button.invoke()
                copy.assert_called_with('shared')
            self.assertEqual(copy.call_count,3)
            self.internet.assert_called_once()
        app.leave()
        app.campaign_dialog(True)
        app.campaign_page.actions['continue'][-1]()
        self.assertEqual(app.party_size,4)
        self.assertEqual(self.internet.call_count,2)
        self.assertEqual(app.invite,'resumed')
        self.assertEqual(len(self.buttons('Copy code')),1)

    def test_ally_disconnect_and_results(self):
        app=self.app
        self.create(3)
        self.assertEqual(len(self.buttons('Copy code')),1)
        app.load_rules(app.local)
        app.snapshot='test'
        for i,s in app.net.seats.items():
            s.joined=s.link.connected=True
            s.name='Ally '+str(i)
            s.army='ger'
            s.stages=[('single_officer(ger)',i)]
        app.render()
        self.assertEqual(len(self.buttons('Copy code')),1)
        self.assertFalse(self.buttons('Select'))
        views=app.roster_views
        self.assertEqual([view.seat for view in views],[0,1,2])
        peer_card.refresh(app)
        self.assertEqual(app.roster_views,views)
        self.assertEqual(app.roster_views[2].headers[-1][1],'II')
        app.net.seats[2].link.connected=False
        peer_card.refresh(app)
        self.assertFalse(self.buttons('Select'))
        self.assertEqual(len(self.buttons('Copy code')),1)
        app.local_stages=(('single_officer(ger)',1),('tiger1h',0))
        app.board=app.party_members()
        app.net.close()
        app.net=m.Session()
        app.net.connected=True
        app.role='guest'
        app.invite=''
        app.seat=1
        app.ready='Battle saved'
        app.report=self.report()
        app.render()
        labels=[w['text'] for w in controls(app.canvas,m.tk.Label)]
        self.assertEqual([r.seat for r in app.roster_views],[0,1])
        self.assertEqual([t[2] for t in app.roster_views[0].tiles],['single_officer(ger)','tiger1h'])
        self.assertEqual(app.roster_views[0].headers[-1][1:],('Reserve','1 unit'))
        self.assertLess(labels.index('BATTLE 1'),labels.index('3 players'))
        self.assertIn('Your gains',labels)
        self.assertIn('Captured',labels)
        self.assertIn('None',labels)
        self.assertFalse(any('XP' in line for line in labels))
        self.assertFalse(any('Personnel' in s or 'Equipment' in s for s in labels))
        self.assertFalse(self.buttons('Copy code'))

    def test_four_cards_keep_their_own_stages_when_balances_change(self):
        app=self.app
        self.create(4)
        app.load_rules(app.local)
        app.snapshot='test'
        app.local_stages=(('single_officer(ger)',1),)
        app.report=self.report()
        app.report.captures=(('tiger1h',2),)
        app.report.changes=(('tiger1h','+2 in reserve'),('squad_sicherung_con(ger)','9 → 5 members'))
        app.report.gains['mp']='59.2'
        for i,s in app.net.seats.items():
            s.joined=s.link.connected=True
            s.name=f'Ally {i}'
            s.army='ger'
            s.balances=dict(mp=str(100+i),rp='5',ap='60',sp='2')
            s.stages=[('single_officer(ger)',i+1)]
        app.render()
        cards=app.party_seats.rows
        labels=[w['text'] for w in controls(app.canvas,m.tk.Label)]
        self.assertLess(labels.index('BATTLE 1'),labels.index('4 players'))
        self.assertIn(' +59.2',labels)
        from ally_roster import CaptureList
        captures,=controls(app.canvas,CaptureList)
        self.assertEqual(captures.counts,{'tiger1h':2})
        self.assertEqual(captures.c.itemcget('quantity','text'),'×2')
        self.assertNotIn('+2 in reserve',labels)
        self.assertNotIn('9 → 5 members',labels)
        self.assertNotIn('(2) Sicherungs squad',labels)
        self.assertEqual([(c.grid_info()['row'],c.grid_info()['column']) for c in cards],
                         [(0,0),(0,1),(1,0),(1,1)])
        self.assertEqual([r.master for r in app.roster_views],cards)
        self.assertEqual([r.headers[-1][1] for r in app.roster_views],['I','II','III','IV'])
        self.assertFalse(self.buttons('Select'))
        self.assertFalse(self.buttons('Share target'))
        app.net.seats[2].balances['mp']='77'
        peer_card.refresh(app)
        self.assertEqual(app.card_values[2,'mp']['text'].strip(),'77')
        self.assertEqual(app.card_values[3,'mp']['text'].strip(),'103')
        self.assertEqual([r.master for r in app.roster_views],cards)
        app.release_for_battle()
        self.assertEqual(set(app.round_art),{0,1,2,3})
