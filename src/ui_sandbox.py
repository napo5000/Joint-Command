"""Offline two to four player lobby. Runs only in a dedicated --sandbox process."""
from copy import copy
from decimal import Decimal
import json
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from uuid import uuid4
import tkinter as tk

from detection import GameState,game_state
from app_version import APP_TITLE
from conquest import Army, Save, read_state
from slots import atomic_json, confirm_result, fingerprint, lobby_copy, remember_lobby
import os
from lobby_overlay import lobby_status
from conquest_menu import BG,PANEL,INK,DIM,GOLD,RULE


class LocalSession:
    can_share=True
    shared=True
    peer_steam_id=0
    def __init__(self,lab):
        self.lab=lab
        self.events=Queue(maxsize=256)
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
        self.code=invitation(secrets.token_bytes(32),shared=hasattr(self,'route'))
        return self.code

    def join(self,code):
        host=self.lab.listener
        if not host or host is self or host.connected:
            raise ValueError('Choose a campaign in the sandbox host window first.')
        if code!=host.code:
            raise ValueError('Paste the current sandbox invitation.')
        guest=next((g for g in self.lab.guests if g.net is self),None)
        if not guest:
            raise ValueError('Use one of the player windows to join the host.')
        if hasattr(host,'route'):
            # The same party host and seat events as an online session, with
            # fixed local identities so a reconnect returns to the right seat.
            index=self.lab.guests.index(guest)+1
            host=self.lab.host.net.seats[index].link
            if host.connected:
                raise ValueError('This player is already connected.')
        self.peer,host.peer=host,self
        self.out,host.out=host.events,self.events
        host.peer_profile=guest.self_profile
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
            raise ValueError('The GOH test save no longer matches the sandbox armies.')
        remember_lobby(live,state,meta)
        return None
    confirm_result(mapped,state,source=live)
    # The temporary copy below is outside the verified profile. Carry the
    # original campaign order forward after validating GoH's actual result.
    mods=meta.get('battle_mods',meta['shared'].get('mods'))
    if mods:
        mapped.info['mods']=mods
    with TemporaryDirectory(dir=local.path.parent) as tmp:
        path=mapped.write(Path(tmp),meta['name'],mapped.info,mapped.army)
        read_state(state,Save(path))
        if fingerprint(live.path)!=live.digest:
            raise ValueError('GOH updated the battle result. Checking the new save.')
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
    def __init__(self,m,folder,*,use_game_mods=False):
        self.m=m
        self.live_home=m.HOME
        self.overlay_factory=m.LobbyOverlay
        self.exported=None
        self.live_result=None
        self.listener=None
        self.paused=False
        self.closed=False
        self.mods=None
        self.active=None
        mod_notice=''
        if use_game_mods:
            from operation import campaign_mods
            profiles=[p.name for p in (self.live_home/'profiles').glob('*') if p.is_dir() and p.name.isdigit()]
            try:
                profile=profiles[0] if len(profiles)==1 else None
                if not profile and profiles:
                    live=game_state(self.live_home,m.game_started())
                    profile=live.session[2] if live.session else None
                if profile in profiles:
                    self.active=campaign_mods(self.live_home,profile,m.game_root())
                elif profiles:
                    mod_notice='Open GoH on your preferred profile, then reopen F8 to test active mods.'
            except (OSError,ValueError) as exc:
                mod_notice=str(exc)
        self.state=GameState(True,None,10,-1,(1,1,'123'))
        m.HOME=folder
        m.OUT=folder/'Joint Command'
        (folder/'profiles/123/campaign').mkdir(parents=True)
        (folder/'log').mkdir()
        (folder/'log/game.log').write_text('GATES OF HELL - v1.069.0')
        # Only the explicit host Open GOH action crosses into the live profile.
        m.Session=m.party.Session=lambda:LocalSession(self)
        m.persona=lambda:'Riley'
        m.LobbyOverlay=lambda:None
        m.game_windows=lambda:[]
        lab=self

        class Preview(m.Manager):
            sandbox=True
            def configure_party(self,*args,**kwargs):
                super().configure_party(*args,**kwargs)
                if self is lab.host:
                    lab.set_count(self.party_size)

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

            def maybe_return_prompt(self):
                # The simulated seats all share this PC. Only a real GOH
                # export should notify the player, once on the host window.
                if lab.exported and self is lab.host:
                    super().maybe_return_prompt()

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

        self.preview=Preview
        self.host=h=Preview()
        h.party_name='Morgan'
        h.self_profile=(h.party_name,None)
        self.guests=[]
        self.panel=p=tk.Toplevel(h,bg=BG)
        from game_backdrop import decorate
        from goh_ui import menu_action
        decorate(p,m.game_root(),'admin')
        p.title('Admin  ·  UI sandbox')
        p.resizable(False,False)
        u=h.u
        self.status=tk.StringVar(p)
        self.notice=tk.StringVar(p,value=mod_notice)
        for text,var,color in [('UI SANDBOX',None,GOLD),('Open GOH adds a real test save.',None,DIM),
                               ('',self.status,INK)]:
            tk.Label(p,text=text,textvariable=var,fg=color,bg=BG,anchor='w',justify='left',
                     font=h.font(22 if text=='UI SANDBOX' else 14,True),wraplength=u(300)).pack(
                         fill='x',padx=u(16),pady=u(5))
        def row(*actions):
            bar=h.frame(p,fill='x',padx=u(14),pady=u(3))
            buttons=[]
            for i,(name,fn) in enumerate(actions):
                bar.columnconfigure(i,weight=1,uniform='actions')
                button=tk.Button(bar,text=name,bg=PANEL,fg=INK,font=h.font(14),relief='flat',
                                 activebackground=RULE,activeforeground=INK,cursor='hand2',
                                 padx=u(6),pady=u(5),command=menu_action(h.art_root,lambda f=fn:self.action(f)))
                button.grid(row=0,column=i,sticky='ew',padx=u(2))
                buttons.append(button)
            return buttons
        self.count_buttons=row(*[(f'{n} players',lambda n=n:self.choose_count(n)) for n in (2,3,4)])
        self.focus_buttons=row(*[(name,lambda i=i:self.focus_player(i))
                                  for i,name in enumerate(('Host','P2','P3','P4'))])
        self.mod_button,=row(('GoH mods off',self.toggle_mods))
        row(('Create sample lobby',self.sample))
        row(('Connect allies',self.connect),('Ready allies',self.ready_ally))
        row(('Ready host',self.ready_host),('Simulate load',self.load))
        row(('Finish battle',self.finish),('With capture',lambda:self.finish(capture=True)))
        self.disconnect_button,_=row(('Disconnect P2',self.disconnect),('Show sync error',self.error))
        row(('Pause / resume',self.pause),('Reset sandbox',self.reset))
        tk.Label(p,textvariable=self.notice,bg=BG,fg=GOLD,justify='left',wraplength=u(290),
                 font=h.font(14)).pack(fill='x',padx=u(12),pady=u(8))
        width=h.winfo_screenwidth()
        for window,title,x,y in [(p,'Admin',0,0),(h,'Host',u(350),0)]:
            window.title(f'Sandbox   /   {title}   ·   {APP_TITLE}')
            window.protocol('WM_DELETE_WINDOW',self.close)
            window.geometry(f'+{min(x,max(0,width-u(670)))}+{y}')
        self.set_count(2)
        if self.active:
            self.toggle_mods()
        else:
            self.mod_button.configure(text='No active GoH mods',state='disabled')
        self.update()

    @property
    def ally(self):
        return self.guests[0]

    def choose_count(self,count):
        if count==len(self.guests)+1:
            return
        if self.host.invite or any(a.net.connected or a.planner or a.campaign_page or a.grab_current()
                                   for a in [self.host,*self.guests]):
            raise ValueError('Reset the sandbox before changing players.')
        self.set_count(count)

    def toggle_mods(self):
        if self.host.invite or any(a.net.connected or a.planner or a.campaign_page for a in [self.host,*self.guests]):
            raise ValueError('Reset the sandbox before changing mods.')
        self.mods=None if self.mods else self.active
        self.mod_button.configure(text='GoH mods on' if self.mods else 'GoH mods off',
                                  fg=GOLD if self.mods else INK)
        for a in [self.host,*self.guests]:
            self.set_profile_mods(a.profile.get())

    def set_profile_mods(self,profile):
        from mod_stack import save_stack
        # Only the list of enabled layers is mirrored to a disposable profile.
        path=self.m.HOME/'profiles'/profile/'options.set'
        path.write_text('{mods '+(save_stack(self.mods) or '')+'}',encoding='utf8')

    def set_count(self,count):
        if count not in (2,3,4):
            raise ValueError('Choose two to four players.')
        h=self.host
        self.target=1
        self.disconnect_button.configure(text='Disconnect P2')
        while len(self.guests)>=count:
            self.dispose(self.guests.pop())
        while len(self.guests)<count-1:
            index=len(self.guests)+1
            profile=str(123+index)
            (self.m.HOME/'profiles'/profile/'campaign').mkdir(parents=True,exist_ok=True)
            self.set_profile_mods(profile)
            g=self.preview()
            g.profiles=[profile]
            g.profile.set(profile)
            g.party_name=('Riley','Casey','Jordan')[index-1]
            g.self_profile=(g.party_name,None)
            g.switch('guest')
            self.guests.append(g)
            g.title(f'Sandbox   /   P{index+1}   ·   {g.party_name}   ·   {APP_TITLE}')
            g.protocol('WM_DELETE_WINDOW',self.close)
            x=min(h.u(995+index*38),max(0,h.winfo_screenwidth()-h.u(680))) - h.u((index-1)*54)
            y=min(h.u(54*index),max(0,h.winfo_screenheight()-h.u(550)))
            g.geometry(f'+{max(0,x)}+{y}')
        h.commanders.set(count)
        for n,b in enumerate(self.count_buttons,2):
            b.configure(bg=GOLD if n==count else PANEL,fg=BG if n==count else INK)
        for i,b in enumerate(self.focus_buttons):
            b.configure(state='normal' if i<count else 'disabled')
        self.panel.lift()

    def focus_player(self,index):
        a=([self.host]+self.guests)[index]
        if index:
            self.target=index
            self.disconnect_button.configure(text=f'Disconnect P{index+1}')
        window=a.planner or a.campaign_page or a
        window.deiconify()
        window.lift()
        self.panel.lift()

    def update(self):
        joined=sum(g.net.connected for g in self.guests)
        self.status.set(('Paused   ·   ' if self.paused else '')+
                        f'{1+joined}/{1+len(self.guests)}   ·   '+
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
        if any(a.planner or a.grab_current() for a in [self.host,*self.guests]):
            raise ValueError('Close the editor or dialog first.')
        self.paused=False
        self.exported=None
        self.state=GameState(True,None,10,-1,(1,1,'123'))
        for a in [self.host,*self.guests]:
            a.leave()
            a.code.set('')
            a.switch('host' if a is self.host else 'guest')
        self.host.commanders.set(1+len(self.guests))

    def sample(self):
        self.reset()
        m=self.m
        files=m.Resources(m.game_root(),self.mods,menu='create')
        try:
            from operation import settings
            regions,sizes,_=settings(files)
            region=next(iter(regions))
            pairs=regions[region]
            army,enemy=('ger','rus') if ('ger','rus') in pairs else pairs[0]
            save=m.campaign_setup.create(m.HOME,m.OUT,files,'123','Exercise '+uuid4().hex[:5],
                                         army,enemy,'standard','normal',region=region,
                                         size='Normal' if 'Normal' in sizes else next(iter(sizes)))
        finally:
            files.close()
        self.host.select_campaign(save,commanders=1+len(self.guests))

    def connect(self):
        if not self.listener:
            raise ValueError('Create a sample lobby or choose a campaign in the host window.')
        if all(g.net.connected for g in self.guests):
            raise ValueError('Already connected.')
        for g in self.guests:
            if not g.net.connected:
                g.switch('guest')
                g.code.set(self.listener.code)
                g.connect()

    def ready_ally(self):
        if any(not a.net.connected or not a.other or a.round_id for a in self.guests):
            raise ValueError('Connect first and wait for faction selection.')
        for index,(a,side) in enumerate(zip(self.guests,('eng','usa','fin'))):
            if a.sent:
                continue
            if not a.planner:
                if not a.local:
                    if a.factions.get(a.faction.get())==self.host.local.info['army']:
                        other=[label for label,v in a.factions.items() if v!=self.host.local.info['army']]
                        if other:
                            a.faction.set(next((label for label,v in a.factions.items() if v==side),other[index%len(other)]))
                    a.build_army()
                else:
                    a.open_planner()
            self.ready(a)

    def ready_host(self):
        a=self.host
        if not a.net.connected or not a.local or a.round_id:
            raise ValueError('Connect the players before readying up.')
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
            known=model.known()
            eligible=[]
            for key,spec in model.units.items():
                if key not in known or not spec['crew'] or 'sp' in spec or Decimal(spec['mp'])>Decimal(model.info['mp']):
                    continue
                try:
                    model.fits(key,1)
                except ValueError:
                    continue
                eligible.append(key)
            if unit not in eligible:
                if not eligible:
                    raise ValueError('Pick a squad in the editor and select Ready.')
                unit=min(eligible,key=lambda k:(bool(model.units[k]['vehicles']),Decimal(model.units[k]['mp']),k))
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
            raise ValueError('Ready all players and wait for the merged save.')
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
        guest=self.guests[self.target-1]
        if not guest.net.connected:
            raise ValueError('Connect the ally first.')
        guest.net.close()
        guest.event(dict(kind='lost',reason='Simulated disconnect.'))

    def error(self):
        for a in [self.host,*self.guests]:
            a.event(dict(kind='sync_error',reason='Check all game versions.',_seat=self.target))

    @staticmethod
    def dispose(app):
        from menu_warmup import clear
        clear(app)
        app.transfer.clear()
        if app.overlay:
            app.overlay.close()
        if app.resources:
            app.resources.close()
        app.net.close()
        # Each player owns a Tk interpreter. Its queued callbacks otherwise
        # survive until the remaining player windows pump the next event.
        for timer in app.tk.splitlist(app.tk.call('after','info')):
            app.tk.call('after','cancel',timer)
        app.destroy()

    def close(self):
        if self.closed:
            return
        self.closed=True
        for app in [*self.guests,self.host]:
            self.dispose(app)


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
    wait_for(lambda:g.other and g.other.info['playedGames']==h.local.info['playedGames'])
    check_cards()
    key=h.report.changes[0][0]
    assert h.report.captures==((key,1),) and not g.report.captures
    from ally_roster import CaptureList
    def lists(parent):
        for child in parent.winfo_children():
            if isinstance(child,CaptureList):
                yield child
            yield from lists(child)
    captures,=lists(h.canvas)
    assert captures.photos.get(key) and not list(lists(g.canvas))
    captures.c.event_generate('<Motion>',x=h.u(10),y=h.u(10))
    assert captures.c.find_withtag('tip')
    captures.hide()
    for view in (h.roster_views[0],g.roster_views[1]):
        assert key in {tile[2] for tile in view.tiles}
    assert any(name==key and stage==0 for name,stage,_ in h.local.army.rows)
    assert not any(name==key for name,_,_ in g.local.army.rows)
    lab.disconnect()
    wait_for(lambda:not h.net.connected)
    lab.reset()


def party_walkthrough(lab,count):
    """Drive the same party UI through a full round, without launching GoH."""
    import time
    lab.choose_count(count)
    lab.sample()
    lab.connect()
    h=lab.host
    players=[h,*lab.guests]
    def wait_for(condition):
        deadline=time.monotonic()+35
        while not condition():
            if time.monotonic()>deadline:
                raise TimeoutError([(a.seat,a.error,a.ready,a.note) for a in players])
            h.update()
            time.sleep(.03)
    wait_for(lambda:all(g.other and len(g.board)==count for g in lab.guests))
    assert len(h.party_seats.rows)==count and h.net.all_connected
    assert [a.seat for a in players]==list(range(count))
    for app in players:
        assert [view.seat for view in app.roster_views]==list(range(count))
        assert [view.master for view in app.roster_views]==app.party_seats.rows
        assert [view.mine for view in app.roster_views]==[i==app.seat for i in range(count)]
    lab.focus_player(count-1)
    lab.disconnect()
    wait_for(lambda:not h.net.seats[count-1].joined)
    assert all(g.net.connected for g in lab.guests[:-1])
    lab.connect()
    wait_for(lambda:h.net.all_connected and lab.guests[-1].other)
    lab.ready_ally()
    wait_for(lambda:h.net.complete and not any(g.syncing for g in lab.guests))
    lab.ready_host()
    wait_for(lambda:h.reload_pending)
    assert len({a.local.path for a in players})==count
    assert len(Save(h.local.path).army.rows)==count
    lab.load()
    wait_for(lambda:all(g.round_id for g in lab.guests))
    lab.finish()
    wait_for(lambda:all(a.report for a in players) and not h.waiting)
    assert all(a.local.info['playedGames']=='1' and len(a.local.army.rows)==1 for a in players)
    assert sum(Decimal(a.report.gains['mp']) for a in players)==200
    lab.reset()


def run(m,smoke=False,demo=False):
    with TemporaryDirectory(prefix='JointCommandSandbox-') as tmp:
        lab=Sandbox(m,Path(tmp),use_game_mods=not (smoke or demo))
        try:
            if smoke:
                walkthrough(lab)
                for count in (3,4):
                    party_walkthrough(lab,count)
                lab.choose_count(2)
            else:
                if demo:
                    lab.sample()
                    lab.connect()
                    lab.ally.lift()
                lab.host.mainloop()
        finally:
            lab.close()
