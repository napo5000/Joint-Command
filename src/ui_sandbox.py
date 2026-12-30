"""Offline two-window UI walkthrough. Runs only in a dedicated --sandbox process."""
from copy import copy
from decimal import Decimal
import json
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from uuid import uuid4
import tkinter as tk

from detection import GameState,game_state
from conquest import Army, Save, read_state
from slots import atomic_json, fingerprint, lobby_copy
import os
from lobby_overlay import lobby_status
from conquest_menu import BG,PANEL,INK,DIM,GOLD,RULE


class LocalSession:
    can_share=True
    def __init__(self,lab):
        self.lab=lab
        self.events=Queue()
        self.out=Queue()
        self.connected=False
        self.peer=None
        self.peer_profile=self.peer_faction=None

    def announce_faction(self,army):
        if self.peer:
            self.peer.peer_faction=army

    def internet(self):
        import secrets
        from session import invitation
        self.lab.listener=self
        self.code=invitation(secrets.token_bytes(32))
        return self.code

    def join(self,code):
        host=self.lab.listener
        if not host or host is self or host.connected:
            raise ValueError('Choose a campaign in the sandbox host window first.')
        if code!=host.code:
            raise ValueError('Paste the current sandbox invitation.')
        self.peer,host.peer=host,self
        self.out,host.out=host.events,self.events
        host.peer_profile=self.lab.ally.self_profile
        self.peer_profile=self.lab.host.self_profile
        host.peer_faction=self.peer_faction=None
        for side in (host,self):
            side.connected=True
            side.events.put(dict(kind='connected'))

    def close(self):
        if self.lab.listener is self:
            self.lab.listener=None
        if self.peer:
            other=self.peer
            other.peer=None
            other.connected=False
            other.out=Queue()
            other.events.put(dict(kind='lost',reason='Simulated disconnect.'))
        self.connected=False
        self.peer=None


def export_test(home,profile,source):
    profiles=home/'profiles'
    choices=[p for p in profiles.iterdir() if p.is_dir() and p.name.isdigit()
             and (not profile or p.name==profile)]
    if len(choices)!=1:
        raise ValueError('Open GOH on your chosen profile first.')
    folder=choices[0]/'campaign'
    if folder.resolve().parent.parent!=profiles.resolve():
        raise ValueError('Unexpected campaign folder.')
    folder.mkdir(exist_ok=True)
    name='JC Test '+uuid4().hex[:8].upper()
    with TemporaryDirectory(dir=folder) as tmp:
        path=source.write(Path(tmp),name,source.info,source.army)
        target=folder/path.name
        os.link(path,target)
    return Save(target)


def live_copy(exported,state,local):
    """Validate a real test slot. Only write into the disposable sandbox."""
    live=Save(exported.path)
    if live.digest==exported.digest:
        return None
    meta=json.loads(state.read_text(encoding='utf8'))
    if (live.path.stem.casefold()!=live.info['name'].strip('"').casefold()
            or fingerprint(live.path)!=live.digest):
        raise ValueError('The GOH test save changed. Waiting for the correct result.')
    mapped=copy(live)
    mapped.path=local.path
    mapped.info=dict(live.info,name=local.info['name'])
    if live.info['playedGames']==meta['shared']['playedGames']:
        if not lobby_copy(mapped,state,meta):
            raise ValueError('The GOH test save no longer matches the two armies.')
        if meta.get('lobby_seed')!=live.info['seed']:
            meta['lobby_seed']=live.info['seed']
            atomic_json(state,meta)
        return None
    read_state(state,mapped)
    with TemporaryDirectory(dir=local.path.parent) as tmp:
        path=mapped.write(Path(tmp),meta['name'],mapped.info,mapped.army)
        read_state(state,Save(path))
        path.replace(local.path)
    return live


def example_capture(save,rules):
    """Use a real vehicle and crew from the selected campaign's catalog."""
    from army_builder import Builder
    builder=Builder(save,rules)
    choices=[(key,unit) for key,unit in rules.get('captures',builder.units).items()
             if len(unit.get('vehicles',()))==1 and unit.get('crew') and 'sp' not in unit
             and not key.startswith(('squad_','inf_crate'))]
    if not choices:
        raise ValueError('This faction has no crewed vehicle in the catalog.')
    # Prefer a recognizable, affordable trophy in the stock sample campaign.
    key,spec=min(choices,key=lambda pair:(pair[0]!='t3476_40',pair[0]!='panzer2c',
                                          abs(pair[1]['cp']-12),pair[0]))
    entries=[('Human',breed) for breed in spec['crew']]
    index,vehicle=spec['vehicles'][0]
    entries.insert(index,('Entity',vehicle))
    members,parts=builder.new_entities(entries)
    capture=Army()
    capture.parts=parts
    capture.rows=[(key,0,' '+' '.join(members))]
    return save.army.combine(capture)


class Sandbox:
    def __init__(self,m,folder):
        self.m=m
        self.live_home=m.HOME
        self.overlay_factory=m.LobbyOverlay
        self.exported=None
        self.live_result=None
        self.listener=None
        self.paused=False
        self.closed=False
        self.state=GameState(True,None,10,-1,(1,1,'123'))
        m.HOME=folder
        m.OUT=folder/'Joint Command'
        (folder/'profiles/123/campaign').mkdir(parents=True)
        (folder/'log').mkdir()
        (folder/'log/game.log').write_text('GATES OF HELL - v1.069.0')
        # Only the explicit host Open GOH action crosses into the live profile.
        m.Session=lambda:LocalSession(self)
        from peer_profile import decode_profile,local_profile
        name,avatar=decode_profile(local_profile())
        ally_profile=(name or 'Riley',avatar)
        m.persona=lambda:ally_profile[0]
        m.LobbyOverlay=lambda:None
        m.game_windows=lambda:[]
        lab=self

        class Preview(m.Manager):
            sandbox=True
            def detect_host(self,force=False):
                pass

            def find_result(self,state):
                if lab.exported and self is lab.host and self.round_id==lab.export_round:
                    if not lab.live_result or fingerprint(lab.exported.path)!=lab.live_result.digest:
                        lab.live_result=live_copy(lab.exported,state,self.local)
                    if not lab.live_result:
                        return None
                return super().find_result(state)

            def game_result(self,battle):
                return lab.live_result or battle

            def return_menu(self):
                if not lab.exported or self.round_id!=lab.export_round:
                    return True
                from goh_window import game_windows
                windows=game_windows()
                if not windows:
                    return True
                current=self.read_game()
                return (len({w[1] for w in windows})==1 and current.menu and bool(current.session)
                        and current.session[2]==lab.exported.path.parent.parent.name)

            def read_game(self):
                if lab.exported and self is lab.host and self.round_id==lab.export_round:
                    live=game_state(lab.live_home,m.game_started())
                    candidate=None
                    if live.candidate and live.candidate[1]==lab.exported.path:
                        if self.reload_pending and m.fingerprint(lab.exported.path)!=lab.exported.digest:
                            live_copy(lab.exported,self.reload_pending[0],self.local)
                        candidate=(live.candidate[0],self.local.path)
                    lab.state=GameState(live.menu,candidate,live.end,live.load,live.session)
                return lab.state

            def clipboard_clear(self):
                pass

            def clipboard_append(self,code):
                lab.code=code

            def clipboard_get(self):
                return getattr(lab,'code','')

            def launch(self):
                if self is lab.host and self.reload_pending and self.net.connected:
                    lab.open_game()

            def open_sandbox(self):
                lab.panel.lift()

            def poll(self):
                if lab.paused:
                    self.after(100,self.poll)
                else:
                    super().poll()

        self.host=h=Preview()
        self.ally=g=Preview()
        h.self_profile=('Morgan',None)
        g.self_profile=ally_profile
        g.switch('guest')
        self.panel=p=tk.Toplevel(h,bg=BG)
        from game_backdrop import decorate
        from goh_ui import menu_action
        decorate(p,m.game_root(),'admin')
        p.title('Admin  ·  UI sandbox')
        p.resizable(False,False)
        u=h.u
        self.status=tk.StringVar(p)
        self.notice=tk.StringVar(p)
        for text,var,color in [('UI SANDBOX',None,GOLD),('Open GOH adds a real test save.',None,DIM),
                               ('',self.status,INK)]:
            tk.Label(p,text=text,textvariable=var,fg=color,bg=BG,anchor='w',justify='left',
                     font=h.font(22 if text=='UI SANDBOX' else 14,True),wraplength=u(300)).pack(
                         fill='x',padx=u(16),pady=u(5))
        for name,fn in [('Create sample lobby',self.sample),('Connect ally',self.connect),
                        ('Ready ally',self.ready_ally),('Ready host',self.ready_host),
                        ('Simulate load',self.load),('Finish battle',self.finish),
                        ('Finish with capture',lambda:self.finish(capture=True)),
                        ('Disconnect ally',self.disconnect),('Show sync error',self.error),
                        ('Pause / resume updates',self.pause),('Reset sandbox',self.reset)]:
            row=h.frame(p,fill='x',padx=u(14),pady=u(2))
            tk.Button(row,text=name,bg=PANEL,fg=INK,font=h.font(15),relief='flat',
                      activebackground=RULE,activeforeground=INK,cursor='hand2',anchor='w',
                      padx=u(12),command=menu_action(h.art_root,lambda f=fn:self.action(f))).pack(fill='x')
        tk.Label(p,textvariable=self.notice,bg=BG,fg=GOLD,justify='left',wraplength=u(290),
                 font=h.font(14)).pack(fill='x',padx=u(12),pady=u(8))
        width=h.winfo_screenwidth()
        for window,title,x,y in [(p,'Admin',0,0),(h,'Host',u(330),0),(g,'Ally',u(1000),u(65))]:
            window.title('Sandbox   /   '+title+'   ·   Joint Command')
            window.protocol('WM_DELETE_WINDOW',self.close)
            window.geometry(f'+{min(x,max(0,width-u(670)))}+{y}')
        self.update()

    def update(self):
        self.status.set(('Paused\n' if self.paused else '')+
                        (lobby_status(self.host) or self.host.ready or self.host.status()))
        self.panel.after(200,self.update)

    def action(self,fn):
        self.notice.set('')
        try:
            fn()
        except Exception as exc:
            self.notice.set(str(exc))

    def pause(self):
        self.paused=not self.paused

    def reset(self):
        if any(a.planner or a.grab_current() for a in (self.host,self.ally)):
            raise ValueError('Close the editor or dialog first.')
        self.paused=False
        self.exported=None
        self.state=GameState(True,None,10,-1,(1,1,'123'))
        for a,role in ((self.host,'host'),(self.ally,'guest')):
            a.leave()
            a.code.set('')
            a.switch(role)

    def sample(self):
        self.reset()
        m=self.m
        files=m.Resources(m.game_root(),None,menu='create')
        try:
            save=m.campaign_setup.create(m.HOME,m.OUT,files,'123','Exercise '+uuid4().hex[:5],
                                         'ger','rus','standard','normal')
        finally:
            files.close()
        self.host.select_campaign(save)

    def connect(self):
        if not self.listener:
            raise ValueError('Create a sample lobby or choose a campaign in the host window.')
        if self.ally.net.connected:
            raise ValueError('Already connected.')
        self.ally.switch('guest')
        self.ally.code.set(self.listener.code)
        self.ally.connect()

    def ready_ally(self):
        a=self.ally
        if not a.net.connected or not a.other or a.sent or a.round_id:
            raise ValueError('Connect first and wait for faction selection.')
        if not a.local:
            if 'Britain' in a.factions:
                a.faction.set('Britain')
            a.build_army()
        elif not a.planner:
            a.open_planner()
        self.ready(a)

    def ready_host(self):
        a=self.host
        if not a.net.connected or not a.local or a.round_id:
            raise ValueError('Connect both windows before readying up.')
        if not a.planner:
            a.open_host_planner()
        self.ready(a)

    def ready(self,a):
        editor=a.planner
        if not editor:
            raise ValueError('Wait for the campaign to sync.')
        model=editor.model
        if not any(s==1 for _,s,_ in model.draft.army.rows):
            unit={'ger':'squad_sicherung_con(ger)','eng':'squad_rear_echelon_early_con(eng)'}.get(model.info['army'])
            if not unit:
                raise ValueError('Pick a squad in the editor and select Ready.')
            model.recruit(unit,1)
        a.finish_planning(editor,True)

    def open_game(self):
        a=self.host
        a.check_reload()
        if not a.reload_pending:
            return
        live=game_state(self.live_home,self.m.game_started())
        if not self.exported or self.export_round!=a.round_id:
            self.live_result=None
            self.exported=export_test(self.live_home,live.session[2] if live.session else None,Save(a.local.path))
            self.export_round=a.round_id
            state,token,_=a.reload_pending
            a.reload_pending=(state,token,live if live.session else None)
        name=self.exported.info['name'].strip('"')
        self.notice.set('GOH test save: '+name)
        if not a.overlay:
            a.overlay=self.overlay_factory()
        a.begin_launch(name,self.exported)

    def load(self):
        a=self.host
        if not a.reload_pending:
            raise ValueError('Ready both players and wait for the merged save.')
        self.exported=None
        a.transfer.clear()
        self.state=GameState(True,None,10,-1,(1,1,'123'))
        state,token,_=a.reload_pending
        a.reload_pending=(state,token,self.state)
        self.state=GameState(False,('Exercise',a.local.path),110,68,self.state.session)
        a.check_reload()

    def finish(self,capture=False):
        a=self.host
        if not a.round_id or a.reload_pending or not a.prepared_army or self.state.menu:
            raise ValueError('Load the combined save first.')
        save=self.m.Save(a.local.path)
        army=example_capture(save,a.rules) if capture else save.army
        self.exported=self.live_result=None
        a.transfer.clear()
        info=dict(save.info,playedGames=str(int(save.info['playedGames'])+1),
                  mp=str(Decimal(save.info['mp'])+200),rp=str(Decimal(save.info['rp'])+2))
        with TemporaryDirectory(dir=self.m.HOME) as tmp:
            save.write(Path(tmp),info['name'].strip('"'),info,army).replace(save.path)
        self.state=GameState(True,None,10,-1,(1,1,'123'))
        a.last_check=0

    def disconnect(self):
        if not self.ally.net.connected:
            raise ValueError('Connect the ally first.')
        self.ally.net.close()
        self.ally.event(dict(kind='lost',reason='Simulated disconnect.'))

    def error(self):
        for a in (self.host,self.ally):
            a.event(dict(kind='sync_error',reason='Check both game versions.'))

    def close(self):
        if self.closed:
            return
        self.closed=True
        for app in (self.ally,self.host):
            app.transfer.clear()
            if app.overlay:
                app.overlay.close()
            if app.resources:
                app.resources.close()
            app.net.close()
            app.destroy()


def walkthrough(lab):
    import time
    h,g=lab.host,lab.ally
    def wait_for(condition):
        deadline=time.monotonic()+15
        while not condition():
            if time.monotonic()>deadline:
                raise TimeoutError((h.error,g.error,h.ready,g.ready))
            h.update()
            time.sleep(.03)
    lab.sample()
    lab.connect()
    wait_for(lambda:g.other)
    assert h.net.peer_profile==g.self_profile and g.net.peer_profile==h.self_profile
    # Preview an unsaved deployment and cancel an inline transfer before readying up.
    h.open_host_planner()
    editor=h.planner
    key='squad_sicherung_con(ger)'
    editor.model.recruit(key,1)
    wait_for(lambda:g.remote_stages==((key,1),))
    assert g.roster_views[1].photos[key] and g.roster_views[1].headers[0][2]=='11/30'
    assert len(g.roster_views[1].headers)==1
    assert not g.roster_views[0].tiles and not h.roster_views[1].tiles
    assert h.roster_views[0].headers==g.roster_views[1].headers
    editor.model.research('reinforcement_stage_2')
    wait_for(lambda:len(g.roster_views[1].headers)==2)
    assert g.roster_views[1].headers[1][1:]==('II','0/40')
    editor.model.undo()
    wait_for(lambda:len(g.roster_views[1].headers)==1)
    shown=[]
    def cancel_share():
        if editor.share_panel is not None:
            shown.append(editor.share_panel.winfo_toplevel() is editor)
            editor.cancel()
    editor.after(50,cancel_share)
    h.share_squad(editor,0)
    assert shown==[True] and not editor.model.sharing
    editor.cancel()
    lab.ready_ally()
    wait_for(lambda:h.other)
    assert h.remote_stages==(('squad_rear_echelon_early_con(eng)',1),)
    lab.ready_host()
    wait_for(lambda:h.reload_pending)
    def check_cards():
        for app,keys in ((h,[key,'squad_rear_echelon_early_con(eng)']),(g,['squad_rear_echelon_early_con(eng)',key])):
            assert [view.tiles[0][2] for view in app.roster_views]==keys
            assert all(view.photos.get(unit) for view,unit in zip(app.roster_views,keys))
    check_cards()
    lab.load()
    wait_for(lambda:g.round_id)
    assert h.resources is None and g.resources is None
    h.render()
    g.render()
    check_cards()
    lab.finish(capture=True)
    wait_for(lambda:h.last_sync.startswith('Battle saved'))
    assert h.resources and g.resources
    assert h.report and g.report and h.report.gains==g.report.gains
    assert h.report.gains['mp']=='100' and h.report.gains['rp']=='1'
    assert len(h.report.changes)==1 and not g.report.changes
    key=h.report.changes[0][0]
    assert any(name==key and stage==0 for name,stage,_ in h.local.army.rows)
    assert not any(name==key for name,_,_ in g.local.army.rows)
    lab.disconnect()
    wait_for(lambda:not h.net.connected)
    lab.reset()


def run(m,smoke=False,demo=False):
    with TemporaryDirectory(prefix='JointCommandSandbox-') as tmp:
        lab=Sandbox(m,Path(tmp))
        try:
            if smoke:
                walkthrough(lab)
            else:
                if demo:
                    lab.sample()
                    lab.connect()
                    lab.ally.lift()
                lab.host.mainloop()
        finally:
            lab.close()
