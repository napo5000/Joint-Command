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

    def test_ally_selection_disconnect_and_results(self):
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
        self.assertEqual(app.share_target,1)
        self.buttons('Select')[0].invoke()
        self.assertEqual(app.share_target,2)
        self.assertEqual(app.roster_views[1].headers[-1][1],'II')
        app.net.seats[2].link.connected=False
        peer_card.refresh(app)
        self.assertEqual(app.share_target,1)
        self.assertEqual(len(self.buttons('Copy code')),1)
        app.board=app.party_members()
        app.net.close()
        app.net=m.Session()
        app.net.connected=True
        app.role='guest'
        app.invite=''
        app.seat=1
        app.ready='Battle saved'
        app.report=SimpleNamespace(number=1,survivors=2,gains=dict.fromkeys(peer_card.KEYS,'3'),changes=[])
        app.render()
        labels=[w['text'] for w in controls(app.canvas,m.tk.Label)]
        self.assertEqual(len(app.roster_views),2)
        self.assertIn('BATTLE 1',labels)
        self.assertIn('2 units remaining',labels)
        self.assertFalse(self.buttons('Copy code'))
