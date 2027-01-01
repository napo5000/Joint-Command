import os, sys, time, json, re, tempfile, hashlib, uuid
# PyInstaller reopens this archive by name for lazy imports. Keep Windows
# from renaming or replacing the file underneath a running instance.
if getattr(sys, 'frozen', False) and sys.platform == 'win32':
    _running_archive = open(sys.executable, 'rb')
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox
from zipfile import ZipFile, BadZipFile
from app_version import APP_TITLE
from conquest import Save, join, split, read_state, install, SHARED, same_setting
from goh_window import user, game, launch_game, game_started, game_windows, present_results
import native_bridge
import native_runtime
import settings
import debrief
import debrief_view
import return_prompt
import battle_exit
import campaign_setup
import squad_share
from detection import game_state
from lobby_overlay import LobbyOverlay
import conquest_menu
import command_badge
import game_backdrop
import menu_motion
from goh_ui import menu_action
import peer_card
import party
from client import campaign_size,client_name
import ally_roster
import menu_warmup
from catalog import Resources, catalog, digest
from operation import check_mods, ModMismatch
from planner import Planner
from planner_theme import lobby_icons
from slots import prepare_slot, publish_new, active, restore, fingerprint, complete_return, reconcile, verify_prepared, atomic_json, resolve_campaign, confirm_result
from capacity import online_rules, validate_pair, host_warning
from conquest import return_plan
from peer_profile import persona
from client import client_path, sync_slot, planning_save, initial_grant, grant_record
from client import has_host_draft, host_budget, save_host_budget, host_roster
from delivery import already_saved, result_id, save_result
from session import campaign, Session, roster, result, unpack

HOME=Path.home()/'Documents'/'My Games'/'gates of hell'
OUT=HOME/'Joint Command'
from conquest_menu import BG, PANEL, INK, DIM, ACCENT as TEAL, EDGE, GOLD, RULE
NAMES=dict(usa='United States',eng='Britain',fin='Finland',rus='Soviet Union',ger='Germany',jap='Japan')
LABELS={'gameVersion':'game version','mods':'enabled mods','playedGames':'battles played','region':'region',
        'duration':'campaign length','difficulty':'difficulty','resources':'resource setting','enemyArmy':'enemy'}


def game_root():
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as key:
        steam=Path(winreg.QueryValueEx(key,'SteamPath')[0])
    libraries=(steam/'steamapps'/'libraryfolders.vdf').read_text(encoding='utf8')
    for folder in [steam,*map(Path,re.findall(r'"path"\s+"([^"]+)"',libraries))]:
        root=folder/'steamapps'/'common'/'Call to Arms - Gates of Hell'
        if (root/'resource'/'gamelogic.pak').is_file():
            return root
    raise ValueError('Could not find Gates of Hell in your Steam libraries.')


def compatible(a,b,allow_empty_host=False):
    if not a or not b:
        return ''
    for field in SHARED:
        x,y=a.info.get(field),b.info.get(field)
        if not same_setting(field,x,y):
            detail='' if field=='mods' else f' ({x} vs {y})'
            return 'Different '+LABELS.get(field,field)+detail+'. Choose matching campaigns.'
    if not all(any(r[1]==1 for r in s.army.rows) for s in ((b,) if allow_empty_host else (a,b))):
        return 'Both players need a squad in stage I. Select Ready in Build Army.'
    return ''


def army_id(save):
    return hashlib.sha256(save.army.text().encode('latin1')).hexdigest()


def pending(folder, exact=None):
    paths=[exact] if exact else sorted(OUT.glob('Joint */commanders.json'),key=lambda p:p.stat().st_mtime,reverse=True)
    for state in paths:
        try:
            if state.with_name('returned.txt').exists() or state.with_name('cancelled').exists():
                continue
            data=json.loads(state.read_text(encoding='utf8'))
            if 'slot' in data and (not state.with_name('active').exists() or data['profile']!=str(folder.resolve())):
                continue
            path=folder/data.get('slot',state.parent.name.lower()+'.sav')
            if path.parent.resolve()!=folder.resolve() or not path.exists():
                continue
            count=int(data['shared']['playedGames'])+1
            with ZipFile(path) as z:
                if not re.search(rb'\{\s*playedGames\s+%d\s*\}'%count,z.read('status')):
                    continue
            battle=Save(path)
            confirm_result(battle,state)
            return battle,state
        except (BadZipFile, FileNotFoundError, PermissionError):
            # GoH can be replacing the archive. Retry on the next poll.
            continue
        except Exception:
            if exact:
                raise


class Manager(tk.Tk):
    seat=0
    party_size=2
    board=()
    result_paths=()

    def party_members(self):
        return party.members(self)

    campaign_page=guest_actions=army_message=None
    report=None
    prompted_report=None
    detected=None
    next_return_check=0
    next_delivery=0
    exit_watch=None
    reviewing=False
    native_enabled=False
    sandbox=False
    remote_status='Connected'
    local_stages=()
    local_unlocks=remote_unlocks=()
    remote_stages=None
    roster_views=()
    sent_balances=None
    assets_released=False

    @property
    def home_path(self):
        return HOME

    setup_notice=''
    settings_notice=''
    automation=settings.Automation()
    orders_id=peer_orders=''
    orders_status=''
    managed=None
    host_prompt=None
    host_confirmed=None
    unsaved_path=None
    host_units=None
    host_cp=None
    next_prepare=0
    planning_warning=''
    mod_warning=''
    next_mod_check=0
    merged_until=0
    reload_pending=None
    prepared_army=None
    def __init__(self):
        super().__init__()
        from conquest_menu import grey_title_bar
        self.bind_all('<Map>',grey_title_bar,add='+')
        self.title(f'{APP_TITLE}   •   Gates of Hell')
        command_badge.install(self)
        self.scale=min(user.GetDpiForSystem()/96,self.winfo_screenwidth()/1000,self.winfo_screenheight()/820)
        self.scale=max(.75,self.scale)
        self.base_scale=self.scale
        self.geometry(f'{self.u(660)}x{self.u(470)}')
        self.minsize(self.u(640),self.u(450))
        self.configure(bg=BG)
        self.option_add('*Font',self.font(15))
        self.option_add('*TCombobox*Listbox.font',self.font(15))
        style=ttk.Style(self)
        style.theme_use('clam')
        style.configure('TCombobox',padding=self.u(6),arrowsize=self.u(16))
        style.map('TCombobox',fieldbackground=[('readonly',EDGE)],foreground=[('readonly',INK)],
                  selectbackground=[('readonly',EDGE)],selectforeground=[('readonly',INK)])
        self.net=Session()
        self.overlay=LobbyOverlay()
        self.building=False
        self.transfer=native_bridge.Session()
        self.automation=settings.Automation.read(OUT)
        try:
            self.native_enabled=not native_runtime.disabled(OUT) and native_runtime.available(game_root())
        except (OSError,ValueError):
            self.native_enabled=False
        self.ally_name=''
        self.shown_identity=None
        self.round_id=None
        self.preparing=None
        self.recovery=None
        self.return_id=None
        self.grant=None
        self.reset_digest=None
        self.legacy=False
        self.detected=None
        self.plan=[]
        self.role='host'
        self.error=self.last_sync=''
        self.syncing=0
        self.connecting=False
        self.planner=self.rules=self.resources=self.rules_key=None
        self.resource_icons={}
        self.test_army=None
        self.factions={}
        self.faction=tk.StringVar(self)
        self.balances=self.remote_balances=None
        self.page='Play'
        self.local=None
        self.next_detection=0
        self.detect_key=None
        self.detection_note=''
        self.ready_digest=None
        self.snapshot=None
        self.watch_key=self.sync_due=self.revision=None
        self.next_scan=0
        self.profiles=[p.name for p in (HOME/'profiles').glob('*') if p.is_dir() and p.name.isdigit()]
        self.profile=tk.StringVar(self,value=self.profiles[0] if len(self.profiles)==1 else '')
        self.other=self.returned=self.waiting=None
        self.note=self.invite=self.ready=''
        self.commanders=tk.IntVar(self,value=2)
        self.party_name=persona()
        self.code=tk.StringVar(self)
        self.sent=False
        self.last_check=0
        self.protocol('WM_DELETE_WINDOW',self.shutdown)
        self.safe(self.detect_host)
        self.render()
        self.after(180,self.poll)
        self.bind('<Configure>',self.resize)
        self.bind_all('<F8>',lambda e:self.safe(self.open_sandbox))

    def open_sandbox(self):
        import subprocess
        cmd=[sys.executable]
        if not getattr(sys,'frozen',False):
            cmd.append(str(Path(__file__).resolve()))
        subprocess.Popen([*cmd,'--sandbox'],env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT='1'),
                         creationflags=subprocess.CREATE_NO_WINDOW)

    def resize(self,event):
        if event.widget!=self:
            return
        scale=max(self.base_scale,min(event.width/680,event.height/510))
        if abs(scale-self.scale)>.15:
            self.scale=scale
            self.after_idle(self.render)

    def u(self,v):
        return round(v*self.scale)

    font = conquest_menu.font

    def frame(self,parent,bg=None,side='top',pad=0,**kw):
        f=tk.Frame(parent,bg=bg or parent['bg'],padx=self.u(pad),pady=self.u(pad))
        f.pack(side=side,**kw)
        return f

    def label(self,parent,text,size=15,color=INK,bold=False,side='top',wrap=550,**kw):
        l=tk.Label(parent,text=text,font=self.font(size,bold),fg=color,bg=parent['bg'],
                   anchor='w',justify='left',wraplength=self.u(wrap),padx=0,pady=0)
        l.pack(side=side,anchor='w',**kw)
        return l

    button = conquest_menu.button

    def combo(self,p,var,values,width=18):
        box=ttk.Combobox(p,textvariable=var,values=values,state='readonly',font=self.font(15),width=width)
        box.pack(side='left',padx=self.u(8))
        return box

    def safe(self,fn):
        try:
            self.error=''
            fn()
        except Exception as e:
            self.error=str(e)
            self.render()

    def shutdown(self):
        if self.planner and not self.save_on_exit(self.planner):
            return
        self.transfer.clear()
        if self.resources:
            self.resources.close()
        menu_warmup.clear(self)
        self.net.close()
        if self.overlay:
            self.overlay.close()
        self.destroy()

    def navigate(self,page):
        if page in ('Help','Settings'):
            self.help_role=self.role
            self.help_session=(self.round_id,self.net.connected)
            self.settings_notice=''
        self.page=page
        self.render()

    def release_for_battle(self,completed=False):
        if not self.sandbox and self.round_id and not completed:
            self.exit_watch=battle_exit.Watch(HOME,self.round_id)
        # Retain the synchronized rules and save metadata for verification and return.
        if self.planner or not self.resources:
            return
        import gc
        from goh_ui import sound_samples
        menu_warmup.clear(self)
        self.round_art={view.seat:view.freeze() for view in self.roster_views}
        self.resources.close()
        self.resources=self.rules_key=None
        self.host_units=self.host_cp={}
        self.assets_released=True
        game_backdrop.backdrop.cache_clear()
        sound_samples.cache_clear()
        self.after_idle(gc.collect)

    def render(self):
        if self.page in ('Help','Settings') and (self.round_id,self.net.connected)!=self.help_session:
            self.page='Play'
        if not self.round_id:
            self.round_art={}
        if self.assets_released and not self.round_id and self.local:
            self.assets_released=False
            self.load_rules(self.other if self.role=='guest' and self.other else self.local)
        if hasattr(self,'canvas'):
            self.canvas.destroy()
        self.canvas=c=tk.Canvas(self,bg=BG,highlightthickness=0)
        c.pack(fill='both',expand=True)
        scene=('results' if self.report else 'lobby' if self.net.connected else
               'waiting' if self.invite or self.connecting else self.role)
        try:
            folder=game_root()
        except (OSError,ValueError):
            folder=None
        if self.page in ('Help','Settings'):
            scene='help'
        previous=self.__dict__.get('menu_scene')
        self.menu_scene=scene
        self.art_root=folder
        art=c.create_image(0,0,anchor='nw')
        root=tk.Frame(c,bg=BG,width=self.u(620),padx=self.u(14),pady=self.u(12),
                      highlightthickness=1,highlightbackground=EDGE)
        win=c.create_window(0,0,window=root,anchor='n',width=self.u(620))
        help_icon=None
        def position_help(height,panel_height):
            if help_icon:
                c.coords(help_icon,self.u(24),max(height-self.u(20),panel_height+self.u(75)))
        offset=0
        def position(progress):
            nonlocal offset
            offset=round(self.u(20)*(1-progress))
            c.coords(win,c.winfo_width()//2,self.u(20)+offset)
        def layout(e):
            content_height=max(e.height,root.winfo_reqheight()+self.u(95 if help_icon else 42))
            if folder:
                from PIL import ImageTk
                background='host' if scene=='guest' else scene
                image=game_backdrop.backdrop(folder,background,e.width,content_height)
                c.wallpaper=ImageTk.PhotoImage(image,master=c)
                c.itemconfigure(art,image=c.wallpaper)
            c.coords(win,e.width//2,self.u(20)+offset)
            position_help(e.height,root.winfo_reqheight())
            c.configure(scrollregion=(0,0,e.width,content_height))
        c.bind('<Configure>',layout)
        def reveal():
            if c.winfo_ismapped():
                menu_motion.tween(c,position)
        c.reveal=reveal
        switching_tabs={previous,scene}=={'host','guest'}
        if previous and previous!=scene and not switching_tabs and not self.campaign_page:
            c.bind('<Map>',lambda e:reveal())
        def fit(e):
            position_help(c.winfo_height(),e.height)
            needed=e.height+self.u(95 if help_icon else 42)
            c.configure(scrollregion=(0,0,c.winfo_width(),max(c.winfo_height(),needed)))
            height=min(needed,self.winfo_screenheight()-max(0,self.winfo_rooty())-self.u(50))
            if self.state()=='normal' and height>self.winfo_height()>1:
                self.geometry(f'{self.winfo_width()}x{height}')
        root.bind('<Configure>',fit)
        self.bind_all('<MouseWheel>',lambda e:c.yview_scroll(-int(e.delta/120),'units'))
        row=self.frame(root,fill='x')
        title='SETTINGS' if self.page=='Settings' else 'JOINT COMMAND'
        command_badge.heading(self,self.label(row,title,28,TEAL,True,'left'))
        if self.page=='Play':
            if self.net.connected or self.invite or self.waiting or self.round_id or self.connecting:
                self.button(row,'Leave',self.leave,side='right')
            self.button(row,'Settings',lambda:self.navigate('Settings'),side='right')
        else:
            self.button(row,'Back',lambda:self.navigate('Play'),side='right')
        self.frame(root,RULE,fill='x',pady=self.u(15)).configure(height=self.u(1))
        if self.page in ('Help','Settings'):
            self.roster_views=()
            self.guest_actions=self.army_message=self.invite_notice=None
            if self.page=='Settings':
                settings.draw(self,root,OUT)
            else:
                self.help(root)
        else:
            self.play(root)
            if scene=='lobby' or (scene in ('host','guest') and not self.managed):
                icon=self.button(c,'?',lambda:self.navigate('Help'))
                icon.configure(font=self.font(25,True),fg=TEAL,padx=0,pady=0)
                outline=icon.master
                outline.pack_forget()
                help_icon=c.create_window(0,0,window=outline,width=self.u(45),height=self.u(45),anchor='sw')
        if self.campaign_page:
            self.campaign_page.lift()

    def confirm_sync(self,what):
        self.last_sync=what+'   ·   '+time.strftime('%H:%M:%S')
        self.syncing=0
        self.error=''

    def status(self):
        if self.connecting:
            return 'Connecting…'
        if not self.net.connected:
            return 'Waiting for ally' if self.invite else 'Not connected'
        return 'Connected'+('   ·   '+self.ally_name[:28] if self.ally_name else '')

    def campaign_dialog(self,resume=False):
        if not self.profiles:
            raise ValueError('Open GOH once to create your player profile.')
        from campaign_dialog import CampaignDialog
        self.campaign_page=CampaignDialog(self,HOME,OUT,game_root(),resume)

    def configure_party(self,save,profile,state,commanders=None):
        # Use the same allocation and stable campaign identity for Continue and
        # a GOH save detected directly, including a re-seeded co-op lobby.
        meta=json.loads(state.read_text('utf8')) if state else None
        size=campaign_size(save,OUT) or commanders or 2
        if meta:
            party.check_size(meta,size)
        self.party_size=size
        self.party_key=client_name(save,seed=meta['shared']['seed'] if meta else None)
        self.commanders.set(size)
        self.profile.set(profile)
        self.seat=0

    def select_campaign(self,save,commanders=None):
        self.report=None
        profile=save.path.parent.name
        target=HOME/'profiles'/profile/'campaign'/save.path.name
        save,state=resolve_campaign(save,target,OUT)
        if not state:
            check_mods(HOME,profile,save.info.get('mods'),self.art_root)
        self.configure_party(save,profile,state,commanders)
        if self.party_size>2 and not state:
            if save.info.get('mods'):
                self.load_rules(save)
            initial_grant(save,OUT,commanders=self.party_size,rules=self.rules if save.info.get('mods') else None)
        self.managed=target
        self.local=save
        self.host_prompt=self.host_confirmed=self.unsaved_path=None
        self.planning_warning=self.detection_note=self.error=self.ready=self.note=''
        self.snapshot=self.detect_key=self.sync_due=self.watch_key=None
        self.round_id=state.parent.name if state else None
        if state:
            self.ready='Prepared campaign found'
        self.resume_return()
        try:
            self.start_invitation()
        except Exception as exc:
            # The campaign is already saved. Allow retry from the lobby.
            self.error=f'Could not create invitation. {exc}'
            self.render()

    def lobby_status(self,row,text):
        label=self.label(row,text,16,TEAL,True,'left',wrap=340)
        if text.endswith('\u2026'):
            def tick(n=1):
                label.configure(text=text[:-1]+'.'*n)
                timer[0]=label.after(400,tick,n%3+1)
            timer=[None]
            tick()
            label.bind('<Destroy>',lambda e:label.after_cancel(timer[0]))

    def play(self,root):
        if self.party_size>2 and (self.role=='guest' or isinstance(self.net,party.Party)):
            import party_lobby
            return party_lobby.draw(self,root)
        self.guest_actions=self.army_message=None
        locked=self.invite or self.net.connected or self.waiting or self.round_id or self.connecting
        toolbar=self.frame(root,fill='x')
        if self.net.connected:
            self.shown_identity=peer_card.identity(self.net)
        elif not locked and not self.managed:
            self.button(toolbar,'Host',lambda:self.switch('host'),self.role=='host')
            self.button(toolbar,'Join',lambda:self.switch('guest'),self.role=='guest')
            if self.role=='host':
                self.button(toolbar,'New campaign',self.campaign_dialog,True,'right')
                self.button(toolbar,'Continue',lambda:self.campaign_dialog(True),side='right')
        self.roster_views=()
        actions=root
        if self.report and (self.net.connected or self.waiting):
            from party_lobby import scrollbar
            scrollbar(self)
            debrief_view.panel(self,root,self.report)
        if self.net.connected:
            actions=self.frame(root,fill='x')
            show_rosters=self.rules and self.snapshot and not (self.waiting or self.returned)
            peer_card.cards(self,root,show_rosters)
            box=self.frame(root,fill='x')
        elif self.managed or self.invite or self.connecting:
            box=self.frame(root,PANEL,pad=15,fill='x',pady=self.u(14))
            box.configure(highlightbackground=RULE,highlightthickness=1)
        else:
            box=root
            toolbar.pack_configure(pady=(0,self.u(14)))
        def metric(title,value,color):
            r=self.frame(box,fill='x',pady=self.u(3))
            self.label(r,title,15,DIM,side='left')
            self.label(r,value,16,color,True,'right',wrap=400)
        if self.managed and not self.net.connected:
            metric('Campaign',self.local.info['name'].strip('"'),TEAL)
        if not self.net.connected and (self.invite or self.connecting):
            metric('Connection',self.status(),INK)
        if self.setup_notice and not self.net.connected:
            self.label(box,self.setup_notice,14,GOLD,wrap=545,pady=self.u(5))
        if self.role=='host' and self.net.connected and self.planning_warning and not (self.round_id or self.waiting or self.returned):
            metric('Cannot merge',self.planning_warning,GOLD)
        warning=self.error or self.transfer.warning or self.mod_warning
        if warning:
            self.label(root,warning,15,GOLD,True,wrap=580,pady=self.u(5))
        row=self.frame(actions,fill='x')
        if not locked and not self.managed:
            tk.Frame(row,bg=BG,width=1,height=self.u(38)).pack(side='left')
        if (self.role=='host' and self.local and (not self.managed or self.net.connected)
                and not (self.preparing or self.round_id or self.waiting or self.returned)):
            if self.net.connected:
                conquest_menu.build_row(self,row,self.open_host_planner,self.faction_labels)
                row=self.frame(actions,fill='x')
            else:
                self.button(row,'Build Army',self.open_host_planner,True,'left')
        if self.preparing:
            self.lobby_status(row,'Waiting for host to load…' if self.role=='guest' else 'Confirming both armies…')
        elif self.returned:
            self.label(row,'Battle saved',16,TEAL,True,'left')
            if self.net.connected and not self.detected and not self.reviewing:
                self.button(row,'Return armies',self.recover,True,'right')
            elif not self.net.connected:
                self.button(row,'Copy code' if self.invite else 'Reconnect',self.copy if self.invite else self.host,True,'right')
        elif self.waiting and self.net.connected and self.other:
            self.button(row,'Retry return',self.send_return,True,'right')
        elif self.ready:
            self.lobby_status(row,self.ready)
            if self.role=='host' and self.round_id and not self.waiting:
                if self.reload_pending:
                    if not self.transfer.active:
                        self.button(row,'Open GOH',self.launch,True,'right')
                self.button(row,'Undo',self.undo,side='right')
                if not self.net.connected:
                    self.button(row,'Copy code' if self.invite else 'Reconnect',self.copy if self.invite else self.host,True,'right')
            elif self.role=='guest' and self.other and self.local and not self.round_id and not self.sent and not self.recovery:
                self.button(row,'Build Army',self.open_planner,True,'right')
        elif self.net.connected:
            if self.role=='host':
                if self.planning_warning:
                    self.label(row,'Adjust your army before starting the lobby.',15,GOLD,wrap=370)
                elif (self.managed or self.host_prompt) and not self.host_confirmed:
                    pass
                elif self.local and self.other and not compatible(self.local,self.other):
                    self.label(row,'Preparing your save…' if self.managed and self.local.path!=self.managed else 'Keep GOH closed or at the main menu.',15,DIM,wrap=360)
                else:
                    self.label(row,'Waiting for your ally’s army',15,DIM,side='right')
            elif not self.other:
                self.label(row,'Receiving campaign…',15,DIM)
            else:
                self.guest_actions=row
                self.draw_guest_actions()
        elif self.invite:
            self.label(row,'Send your private code to your ally.',15,DIM,side='left')
            self.button(row,'Copy code',self.copy,True,'right')
        elif self.role=='host':
            if self.detection_note and not self.waiting:
                self.label(row,self.detection_note,16,GOLD,True,'left',wrap=565)
            elif self.local:
                if self.managed:
                    self.button(row,'Back',lambda:self.switch('host'))
                else:
                    self.label(row,self.local.info['name'].strip('"'),16,TEAL,True,'left',wrap=185)
                self.button(row,'Create invitation',self.host,True,'right')
            else:
                self.label(row,'Create a campaign or continue a saved one.',16,DIM,side='left',wrap=540)
        elif not self.connecting:
            if len(self.profiles)>1:
                self.label(row,'Profile',14,DIM,side='left')
                self.combo(row,self.profile,self.profiles,width=12)
            self.label(row,'Code',15,DIM,side='left')
            entry=tk.Entry(row,textvariable=self.code,bg=PANEL,fg=INK,insertbackground=INK,font=self.font(16),relief='flat')
            entry.configure(highlightbackground=RULE,highlightcolor=GOLD,highlightthickness=1)
            entry.pack(side='left',fill='both',expand=True,padx=(self.u(8),self.u(3)))
            entry.bind('<Return>',lambda e:menu_action(self.art_root,lambda:self.safe(self.connect))())
            def paste_code(event=None):
                try:
                    value=self.clipboard_get().strip()
                except tk.TclError:
                    return 'break'
                if value:
                    self.code.set(value)
                    entry.selection_clear()
                    entry.icursor('end')
                    entry.xview_moveto(1)
                entry.focus_set()
                return 'break'
            for shortcut in ('<Control-v>','<Control-V>','<<Paste>>'):
                entry.bind(shortcut,paste_code)
            entry.focus_set()
            self.button(toolbar,'Connect',self.connect,True,'right')
            self.button(toolbar,'Paste',paste_code,side='right')
        self.invite_notice=None
        if self.invite and not self.net.connected:
            text=self.note if not self.error and self.note!=self.transfer.warning else ''
            self.invite_notice=self.label(root,text,14,DIM,wrap=580,pady=self.u(8))
            self.invite_notice.configure(height=2,anchor='nw',justify='left')
        elif not self.army_message and not self.error and self.note and self.note!=self.transfer.warning and (self.ready or self.returned or self.waiting or self.role=='guest' and self.other and not self.sent):
            self.label(actions,self.note,14,DIM,wrap=580,pady=self.u(8))

    def draw_guest_actions(self):
        row=self.guest_actions
        for child in row.winfo_children():
            child.destroy()
        if not self.local:
            conquest_menu.faction_row(self,row)
            return
        aligned=not self.reset_digest and self.local.info['playedGames']==self.other.info['playedGames']
        conquest_menu.build_row(self,row,self.open_planner if aligned else self.build_army,self.faction_labels)
        self.army_message=self.label(row,'',14,DIM,wrap=580)
        self.refresh_army()

    def refresh_army(self):
        peer_card.refresh(self)
        if self.role=='guest' and self.army_message:
            text=self.note if not self.error and not self.planner else ''
            if self.sent:
                text='Syncing...' if self.syncing else 'Waiting for the host to start'
            self.army_message.configure(text=text)

    faction_labels=NAMES

    def check_game_mods(self,save,*,prepared=False):
        profile=self.__dict__.get('profile')
        if profile is not None:
            # On Continue the live slot may already be in GoH's lobby order.
            # Check the profile against the original campaign, then verify the slot separately.
            info=json.loads(self.reload_pending[0].read_text('utf8'))['shared'] if prepared else save.info
            check_mods(HOME,profile.get(),info.get('mods'),self.art_root)

    def check_guest_mods(self,host):
        # The roster and report are safe to open once the installed catalog
        # matches. The active GoH selection matters when deploying that roster.
        try:
            self.check_game_mods(host)
        except ModMismatch as exc:
            self.mod_warning=str(exc)
        else:
            self.mod_warning=''
        return not self.mod_warning

    def load_rules(self,save):
        online='seed' in save.info
        key=(online,self.party_size,*(save.info.get(k) for k in ('mods','gameVersion','army','enemyArmy','region','resources')))
        if self.rules_key!=key:
            from joint_orders import identify
            try:
                self.orders_id,self.orders_status=identify(game_root(),save.info.get('mods'))
            except (OSError,ValueError,BadZipFile):
                self.orders_id,self.orders_status='','Manual assignment · check mission mods'
            files=Resources(game_root(),save.info.get('mods'))
            try:
                host_cp={}
                host_units={}
                rules=catalog(files,save.info,host_cp,host_units)
                labels=NAMES
                if files.mods:
                    from campaign_labels import faction_names
                    from operation import settings as campaign_settings,lobby_sides
                    labels={**NAMES,**faction_names(files)}
                    # Conversions can leave vanilla research files mounted while
                    # replacing the entire list of playable armies.
                    regions=campaign_settings(files)[0]
                    playable=lobby_sides(files,regions,save.info)
                    if save.info['army'] not in playable:
                        raise ValueError('The host faction is unavailable in the active Conquest rules.')
                    rules['factions']={k:v for k,v in rules['factions'].items() if k in playable}
                    rules['gameplay']=files.gameplay_id
                if online:
                    rules=online_rules(rules,self.party_size)
                icons=lobby_icons(files,rules)
            finally:
                files.close()
            if self.resources:
                self.resources.close()
            self.assets_released=False
            self.resources,self.rules,self.rules_key=files,rules,key
            self.resource_icons=icons
            self.faction_labels=labels
            self.host_cp=host_cp
            self.host_units=host_units
            self.rules_id=digest(rules)

    def set_factions(self,host):
        from campaign_labels import faction_choices
        code=host.info['army']
        labels=getattr(self,'faction_labels',NAMES)
        choices=faction_choices([code,*self.rules['factions']],labels)
        self.factions={label:side for side,label in choices.items()}
        self.faction.set(next(iter(self.factions)))

    def reset_party(self):
        self.mod_warning=''
        self.seat=0
        self.party_size=2
        self.party_key=None
        self.result_paths=self.board=()
        if 'commanders' in vars(self):
            self.commanders.set(2)

    def switch(self,role):
        self.exit_watch=None
        return_prompt.dismiss(self)
        self.reset_party()
        self.report=None
        self.managed=None
        self.host_prompt=self.host_confirmed=self.unsaved_path=None
        self.local=self.detect_key=None
        self.next_detection=0
        self.role=role
        self.error=self.last_sync=''
        self.note=''
        self.returned=None
        self.render()

    def leave(self):
        self.exit_watch=None
        return_prompt.dismiss(self)
        self.reset_party()
        if self.campaign_page:
            self.campaign_page.destroy()
        self.report=self.detected=None
        if self.managed:
            self.managed=self.local=self.host_prompt=self.host_confirmed=None
        self.planning_warning=''
        self.merged_until=0
        self.reload_pending=None
        self.prepared_army=None
        if self.overlay:
            self.overlay.close()
        self.building=False
        self.rules_key=None
        self.net.close()
        self.net=Session()
        self.error=self.last_sync=self.ally_name=''
        self.syncing=0
        self.connecting=False
        if self.role=='guest':
            self.local=None
        self.plan=[]
        self.round_id=None
        self.preparing=self.recovery=self.return_id=None
        self.grant=self.reset_digest=None
        self.other=self.waiting=None
        self.invite=self.ready=self.note=''
        self.sent=False
        self.returned=None
        self.transfer.clear()
        self.render()

    def changed(self):
        self.plan=[]
        self.sent=False
        self.ready=''
        self.transfer.clear()
        self.note='Campaign selected.' if self.local else 'No compatible campaign found.'
        self.returned=None
        if self.role=='host' and self.net.connected and self.local:
            self.publish()
        self.render()

    def detect_host(self,force=False):
        if (self.managed or self.planner or self.role!='host' or self.invite or self.net.connected or self.connecting
                or self.round_id or self.waiting or self.returned):
            return
        now=time.monotonic()
        if not force and now<self.next_detection:
            return
        self.next_detection=now+1
        hint=''
        path=None
        try:
            current=self.read_game()
            candidate=current.candidate
            if (current.menu and self.local and self.host_confirmed==(self.local.path,self.local.digest)
                    and current.session[2]==self.local.path.parent.parent.name
                    and fingerprint(self.local.path)==self.local.digest):
                return
            if candidate:
                name,path=candidate
            if self.unsaved_path!=path:
                self.unsaved_path=None
            key=None
            save=None
            if path and not path.is_file():
                self.unsaved_path=path
                hint=f'{name} is open. Save now. If locked, deploy one cheap stage I squad first. Then select Build Army.'
            elif path:
                stat=path.stat()
                key=(path,stat.st_mtime_ns,stat.st_size,stat.st_ino)
                if not force and key==self.detect_key and self.local:
                    return
                save=Save(path)
                if (save.info['name'].strip('"').casefold()!=path.stem.casefold()
                        or fingerprint(path)!=save.digest):
                    save=key=None
                    hint=f'Waiting for {name} to finish saving. Check the campaign name if this persists.'
                elif not any(stage==1 for _,stage,_ in save.army.rows):
                    hint=f'{name} is saved. Deploy to stage I in Build Army and select Ready.'
        except (OSError,ValueError,BadZipFile,KeyError,IndexError):
            save=key=None
            if path:
                hint=f'Found {name}, but cannot read the save yet. Retrying automatically.'
        if not save and not self.local and hint==self.detection_note:
            return
        self.detection_note=hint
        if save and self.local and save.path==self.local.path and save.digest==self.local.digest:
            save=self.local
            if self.host_confirmed:
                self.detection_note=''
        else:
            self.host_prompt=self.host_confirmed=None
        self.local=self.detect_key=None
        self.error=self.last_sync=self.ready=''
        if save:
            state=active(save,OUT)
            self.configure_party(save,save.path.parent.parent.name,state)
            self.local,self.detect_key=save,key
            if state:
                self.round_id=state.parent.name
                self.ready='Prepared campaign found'
                self.note='Reconnect your ally or undo this unplayed battle.'
        else:
            self.reset_party()
        self.render()

    def host(self):
        previous=self.local
        self.detect_host(force=True)
        if not self.local or not previous or previous.path!=self.local.path or previous.info['seed']!=self.local.info['seed']:
            raise ValueError('Open your campaign in Gates of Hell and check the detected name.')
        self.resume_return()
        self.start_invitation()

    def start_invitation(self):
        if not self.invite:
            if self.party_size>2:
                party.start(self,OUT)
            else:
                self.invite=self.net.internet()
        self.render()

    def copy(self):
        try:
            self.clipboard_clear()
            self.clipboard_append(self.invite)
        except tk.TclError:
            notice='Clipboard unavailable. Try Copy code again.'
            color=GOLD
        else:
            notice=('Invitation copied. Send this code privately to all allies.' if self.party_size>2
                    else 'Invitation copied. Send it privately to your ally. Keep this app running.')
            color=DIM
        if self.party_size==2:
            self.note=notice
        label=self.invite_notice
        if label is not None and label['text']!=notice:
            label.configure(text=notice,fg=BG)
            menu_motion.tint(label,fg=color)

    def client_folder(self):
        if not self.profiles:
            raise ValueError('Launch Gates of Hell once to create your profile, then restart Joint Command.')
        if self.profile.get() not in self.profiles:
            raise ValueError('Choose your local game profile first.')
        return HOME/'profiles'/self.profile.get()/'campaign'

    def build_army(self):
        if self.round_id or self.preparing or self.recovery:
            raise ValueError('This army is in battle.')
        if self.local and not self.local.path.exists():
            raise ValueError('Client slot is missing. Check your profile and backups before continuing.')
        if not self.local and self.grant is None and not client_path(self.other,self.client_folder()).is_file():
            raise ValueError('This campaign has already shared resources. Restore the matching Client save from backup.')
        faction=self.factions.get(self.faction.get())
        if self.reset_digest:
            if not messagebox.askyesno('Older client draft',
                    'This draft used a different starting budget. Back it up and start a new army with your equal share?',
                    parent=self,default='no'):
                return
            faction=self.local.info['army']
        self.local=sync_slot(self.other,self.client_folder(),OUT/'Client backups',faction=faction,rules=self.rules,
                             grant=self.grant,reset_digest=self.reset_digest)
        self.reset_digest=None
        self.net.announce_faction(self.local.info['army'])
        if self.__dict__.get('card_states') and self.card_states[0].winfo_exists():
            peer_card.update_flag(self,0,self.local.info['army'])
        self.open_planner()
        if self.guest_actions:
            self.draw_guest_actions()

    def open_host_planner(self):
        if self.managed and not self.net.connected:
            raise ValueError('Invite your ally and wait for them to join first.')
        if self.planner or self.preparing or self.round_id or self.waiting or self.returned:
            return
        source=Save(self.local.path)
        if source.digest!=self.local.digest or active(source,OUT):
            raise ValueError('Wait for the host campaign to finish syncing.')
        self.load_rules(source)
        starting=self.rules['economy']['start'] if self.unsaved_path==source.path and source.info['playedGames']=='0' else None
        self.grant=initial_grant(source,OUT,starting,self.party_size,rules=self.rules)
        self.unsaved_path=None
        draft=host_budget(source,self.grant,OUT)
        side=source.info['army']
        factions=self.rules['factions'].copy()
        units=factions[side]['units'].copy()
        extra=self.host_units.get(side,{})
        for key,_,_ in draft.army.rows:
            if key not in units and key in extra:
                units[key]=dict(extra[key],owned_only=True)
        factions[side]=dict(factions[side],units=units)
        self.host_prompt=(source.path,source.digest)
        self.host_confirmed=None
        self.planner=Planner(self,draft,dict(self.rules,factions=factions),self.resources)
        self.planner.notice=host_warning(host_roster(draft,self.grant),self.validation_rules(),self.grant) or 'Your share only. Make all purchases here and select Ready. Invite your ally before returning to the GOH main menu.'
        squad_share.resume(self,self.planner,OUT)
        self.planner.refresh()
        self.refresh_army()

    def open_planner(self):
        if self.planner:
            self.planner.lift()
            return
        if self.round_id or self.preparing or self.recovery or self.role!='guest':
            raise ValueError('This army is in battle.')
        if self.reset_digest:
            raise ValueError('Open the matching draft before editing this army.')
        self.transfer.clear()
        self.planner=Planner(self,self.local,self.rules,self.resources)
        squad_share.resume(self,self.planner,OUT)
        self.ready_digest=None
        if self.net.connected and self.other:
            self.net.out.put_nowait(dict(kind='editing',based_on=self.snapshot))
            self.sent=False
            self.syncing=0
        self.refresh_army()

    def share_squad(self,editor,index):
        squad_share.send(self,editor,index,OUT)

    def save_draft(self,editor):
        model=editor.model
        if model.version==editor.saved_version:
            return
        if editor.testing:
            from copy import deepcopy
            self.test_army=deepcopy(model.draft)
        elif self.role=='host':
            save_host_budget(model.draft,self.grant,OUT,rules=self.rules)
        else:
            if self.round_id or not self.local or self.local.digest!=model.local.digest or self.rules_id!=editor.rules_id:
                raise ValueError('Campaign changed during planning. Reopen the builder.')
            self.local=model.local=model.save(OUT/'Client backups',ready=False)
        editor.saved_version=model.version
        if not editor.testing:
            self.local_stages=ally_roster.deployment(model.draft)
            self.local_unlocks=ally_roster.unlocked(model.draft)
            self.balances=peer_card.amounts(model.info,self.rules)

    def save_on_exit(self,editor):
        try:
            self.save_draft(editor)
        except (ValueError,OSError,BadZipFile) as exc:
            if not messagebox.askyesno('Unsaved army changes',
                    f'{exc}\n\nDiscard unsaved changes and close the editor? The current save on disk will be kept.',
                    parent=editor,default='no'):
                return False
            if not editor.testing and self.role=='host':
                # The host edits a separate draft. Keep watching the original
                # campaign, even when there is no connected ally.
                self.host_confirmed=None
                self.error='Unsaved edits discarded. Reopen Build Army to resume your last saved draft.'
            elif not editor.testing:
                self.local=None
                self.ready_digest=None
                try:
                    latest=Save(editor.model.local.path)
                    if self.other and latest.info['seed']==self.other.info['seed']:
                        self.local=latest
                except (OSError,ValueError,KeyError,BadZipFile):
                    pass
                self.error='Draft discarded. Reopen Build Army to reload the current save.'
        return True

    def finish_planning(self,editor,ready):
        if ready and editor.model.sharing:
            raise ValueError('Confirm the squad transfer before selecting Ready.')
        if self.role=='host' and not editor.testing:
            if ready:
                self.save_draft(editor)
                editor.model.validate()
                planned=host_roster(editor.model.draft,self.grant)
                problem=host_warning(planned,self.validation_rules(),self.grant)
                if problem:
                    raise ValueError(problem)
                if fingerprint(planned.path)!=planned.digest:
                    raise ValueError('GOH changed the campaign. Exit and reopen Build Army.')
                self.local=planned
                self.host_confirmed=self.host_prompt
                self.planning_warning=self.detection_note=self.error=''
                if self.net.connected and self.snapshot!=planned.digest:
                    self.publish()
            elif not self.save_on_exit(editor):
                return
            editor.destroy()
            self.planner=None
            if self.error:
                self.render()
            else:
                self.refresh_army()
            return
        if ready:
            self.save_draft(editor)
        elif not self.save_on_exit(editor):
            return
        ready_key=None
        if ready:
            editor.model.validate()
            if not editor.testing:
                if not self.net.connected or not self.other or self.round_id or not self.local or self.local.digest!=editor.model.local.digest or self.rules_id!=editor.rules_id:
                    raise ValueError('Reconnect to the current campaign before readying up.')
                stat=self.local.path.stat()
                ready_key=(self.local.path,stat.st_ino,stat.st_mtime_ns,stat.st_size)
                self.publish()
                self.ready_digest=self.local.digest
        editor.destroy()
        self.planner=None
        self.watch_key=ready_key
        self.sync_due=None
        self.next_scan=0
        if self.mod_warning or (self.error and not self.local):
            self.render()
        elif not editor.testing:
            self.refresh_army()

    def connect(self):
        self.reset_party()
        if self.code.get().strip()=='1':
            if self.net.connected or self.connecting or self.round_id or self.role!='guest':
                raise ValueError('Leave the current session before testing.')
            if self.planner:
                self.planner.lift()
                return
            sample=Save.__new__(Save)
            sample.info=dict(army='ger',enemyArmy='rus',resources='3',playedGames='0')
            sample.files={}
            self.load_rules(sample)
            draft=self.test_army or planning_save(sample,rules=self.rules)
            self.planner=Planner(self,draft,self.rules,self.resources,testing=True)
            return
        self.client_folder()
        self.rules_key=None
        self.local=self.other=None
        self.round_id=None
        self.preparing=self.recovery=None
        self.grant=self.reset_digest=None
        self.sent=False
        self.net.close()
        self.net=Session()
        folder=OUT/'Identities'/self.profile.get()
        self.net.identity=lambda campaign:party.guest_identity(folder,campaign)
        self.net.join(self.code.get().strip())
        self.connecting=True
        self.note='Connecting to host…'
        self.render()

    def validation_rules(self):
        return dict(self.rules,host_cp=self.host_cp or {})

    def send_campaign(self,save,state=None,only=None):
        self.building=False
        self.snapshot=save.digest
        self.other=None
        self.load_rules(save)
        self.grant=None if state else initial_grant(save,OUT,commanders=self.party_size,rules=self.rules)
        if not state and has_host_draft(save,OUT):
            # A restored draft may include spending or transfers absent from
            # the live slot. Wait for the host to confirm it before merging.
            self.host_prompt=(save.path,save.digest)
        draft=None if state else host_budget(save,self.grant,OUT)
        self.local_stages=ally_roster.deployment(draft)
        self.local_unlocks=ally_roster.unlocked(draft)
        self.balances=peer_card.amounts(draft.info,self.rules) if draft else None
        if state or not self.report or self.party_size!=2:
            self.remote_stages=self.remote_balances=None
        self.sent_balances=None
        self.planning_warning='' if state else host_warning(save,self.validation_rules(),self.grant)
        packet=dict(campaign(save),catalog=self.rules,recovery=bool(state),protocol=2,grant=self.grant,orders_id=self.orders_id)
        if state:
            meta=json.loads(state.read_text(encoding='utf8'))
            party.check_size(meta,self.party_size)
            if self.waiting:
                self.return_preview(meta)
            else:
                personal=meta['players'][0]['personal']
                self.balances=peer_card.amounts(personal,self.rules)
                self.local_stages=tuple((k,s) for k,s,_ in debrief.host_rows(meta))
                self.local_unlocks=ally_roster.unlocked_info(personal)
            packet.update(battle=state.parent.name,revision=meta.get('revision'),**self.host_preview())
            if self.waiting and self.party_size==2:
                self.return_id=result_id(Save(self.waiting))
                packet['result_id']=self.return_id
        if self.party_size>2:
            party.send_campaign(self,packet,meta if state else None,only)
        else:
            self.net.out.put_nowait(packet)

    def auto_sync(self,now):
        if self.planner or self.preparing:
            return
        if self.mod_warning and self.role=='guest' and self.net.connected and self.other:
            if now<self.next_mod_check:
                return
            self.next_mod_check=now+2
            before=self.mod_warning
            self.check_guest_mods(self.other)
            if self.mod_warning!=before:
                self.render()
            if self.mod_warning:
                return
            if self.ready_digest and not self.sent:
                self.sync_due=now
        # Watch only the selected planning slot. Combined battle saves belong to recovery.
        if (not self.net.connected or self.round_id or self.returned
                or self.waiting or self.role=='guest' and not self.other or now<self.next_scan):
            return
        self.next_scan=now+0.5
        if self.local:
            path=self.local.path
        elif self.role=='guest':
            path=client_path(self.other,self.client_folder())
            if not path.exists():
                return
        else:
            return
        try:
            stat=path.stat()
            key=(path,stat.st_ino,stat.st_mtime_ns,stat.st_size)
        except OSError:
            key=(path,None)
        if key!=self.watch_key:
            self.watch_key=key
            self.sync_due=now+2
            if self.role=='guest' and self.sent:
                self.net.out.put_nowait(dict(kind='editing',based_on=self.snapshot))
                self.sent=False
                self.syncing=0
                self.note='Waiting for the save to finish…'
                self.render()
            return
        if self.sync_due is None or now<self.sync_due:
            return
        self.sync_due=None
        try:
            latest=Save(path)
            if self.local and (latest.info['seed']!=self.local.info['seed'] or latest.info['army']!=self.local.info['army']):
                raise ValueError('The selected campaign was replaced. Reconnect to choose the correct army.')
            if self.role=='host':
                if active(latest,OUT) or latest.digest==self.snapshot:
                    return
                self.other=None
            self.local=latest
            if self.role=='guest' and not any(stage==1 for _,stage,_ in latest.army.rows):
                self.note='Add a squad to stage I in Build Army.'
                self.refresh_army()
                return
            if self.role=='guest' and self.ready_digest not in ('recovery',latest.digest):
                self.ready_digest=None
                self.error=''
                self.note='Select Ready in Build Army to sync your army.'
                self.refresh_army()
                return
            self.publish()
        except Exception as exc:
            self.sync_due=now+5
            message='Auto-sync will retry. '+str(exc)
            if self.error!=message:
                self.error=message
                self.render()

    def publish(self):
        if not self.local:
            raise ValueError('Select a campaign first.')
        if self.role=='guest' and not any(r[1]==1 for r in self.local.army.rows):
            raise ValueError('Add a squad to stage I in Build Army before syncing.')
        if not self.round_id and fingerprint(self.local.path)!=self.local.digest:
            raise ValueError('Campaign changed in the game. Waiting for the save to finish.')
        if self.role=='host':
            self.error=self.ready=''
            self.send_campaign(self.local)
            self.note='Campaign shared. Waiting for your ally’s army.'
        else:
            # Construct the outgoing roster without rewriting the game's planning slot.
            if not self.recovery and not self.check_guest_mods(self.other):
                self.sent=False
                self.syncing=0
                if not self.planner:
                    self.render()
                return
            if (self.local.path!=client_path(self.other,self.client_folder())
                    or self.local.info['seed']!=self.other.info['seed']
                    or self.local.info['name'].strip('"').lower()!=self.local.path.stem.lower()):
                raise ValueError('Client slot belongs to another campaign.')
            if self.local.info['playedGames']!=self.other.info['playedGames']:
                raise ValueError('Open Build Army to align your army with this round.')
            draft=planning_save(self.other,self.local,rules=self.rules)
            self.revision=self.local.digest
            msg=dict(roster(draft,None,rules=self.rules),display=self.party_name if self.sandbox else persona(),player_ready=True,based_on=self.snapshot,
                     revision=self.revision,rules_id=self.rules_id,protocol=2,orders_id=self.orders_id)
            if self.party_size>2:
                msg.update(protocol=3,seat=self.seat)
            self.net.out.put_nowait(msg)
            self.sent=True
            self.syncing=time.monotonic()
            self.note='Keep this app open and accept the Steam invite when the host is ready.'
        if self.planner:
            self.refresh_army()
        else:
            self.render()

    def can_prepare(self):
        if self.managed and (self.local.path!=self.managed or not game_windows()):
            return True
        current=self.read_game()
        return current.menu and bool(current.session) and current.session[2]==self.local.path.parent.parent.name

    def auto_prepare(self,now):
        if (self.planner or self.role!='host' or not self.net.connected or not self.local or not self.other
                or (self.managed or self.host_prompt) and self.host_confirmed!=(self.local.path,self.local.digest)
                or not self.revision or self.preparing or self.round_id or self.waiting
                or self.returned or self.planning_warning or self.sync_due is not None
                or now<self.next_prepare):
            return
        self.next_prepare=now+0.5
        if not self.can_prepare():
            return
        # Let auto_sync publish the final save before locking either roster.
        if fingerprint(self.local.path)!=self.snapshot:
            return
        self.prepare()

    def host_preview(self):
        return dict(stages=self.local_stages,unlocked=self.local_unlocks,values=self.balances)

    def receive_preview(self,m):
        if (stages:=ally_roster.decode(m.get('stages'))) is not None:
            self.remote_stages=stages
            self.remote_unlocks=ally_roster.decode_unlocks(m.get('unlocked'))
            self.remote_balances=peer_card.amounts(m.get('values'),self.rules)
            self.remote_status='Ready'

    def prepare(self):
        if self.planner or (self.managed or self.host_prompt) and self.host_confirmed!=(self.local.path,self.local.digest):
            raise ValueError('Select Ready in Build Army before preparing.')
        if self.planning_warning:
            raise ValueError(self.planning_warning)
        if self.preparing or self.round_id or self.waiting or self.returned:
            raise ValueError('A battle is already in progress.')
        if not self.net.connected or not self.other or not self.revision:
            raise ValueError('Wait for your ally to select Ready.')
        self.require_menu()
        self.check_game_mods(self.local)
        self.error=''
        self.check_pair()
        token=uuid.uuid4().hex
        if self.party_size>2:
            party.prepare(self,token)
        else:
            validate_pair(self.local,self.other,self.validation_rules())
            self.net.out.put_nowait(dict(kind='prepare',token=token,snapshot=self.snapshot,revision=self.revision,**self.host_preview()))
        self.preparing=token
        self.prepare_until=time.monotonic()+30
        self.render()

    def check_pair(self):
        if active(self.local,OUT):
            raise ValueError('This campaign already has a pending battle. Reconnect the original ally or undo it.')
        if self.snapshot!=self.local.digest or fingerprint(self.local.path)!=self.local.digest:
            raise ValueError('Your campaign changed. Wait for automatic sync before pairing.')

    def read_game(self):
        return game_state(HOME,game_started())

    def require_menu(self):
        if not self.can_prepare():
            raise ValueError('Return to the Gates of Hell main menu on the same profile, then try again.')

    def party_confirmed(self):
        if self.party_size==2:
            return self.net.connected
        return self.net.complete and all(s.accepted for s in self.net.seats.values())

    def require_confirmed_party(self):
        self.require_menu()
        if not self.party_confirmed():
            raise ValueError('A player disconnected. Reconnect and select Ready again.')

    def commit_pair(self):
        self.check_pair()
        orders=self.orders_id if self.orders_id==self.peer_orders else ''
        if self.party_size>2:
            path=party.merge(self,OUT)
            state=path.with_name('commanders.json')
            meta=json.loads(state.read_text('utf8'))
            meta['army_ids']=[army_id(s.roster) for s in self.net.seats.values()]
            atomic_json(state,meta)
        else:
            path=join(self.local,self.other,OUT,revision=self.revision,rules=self.validation_rules(),
                      grant=self.grant,orders=orders,native=self.native_enabled)
        path.with_name('ally.id').write_text(army_id(self.other),encoding='ascii')
        if self.managed and self.local.path!=self.managed:
            self.local=publish_new(self.local,path,self.managed,guard=self.require_confirmed_party)
        else:
            prepare_slot(self.local,path,guard=self.require_menu,connected=self.party_confirmed)
        self.await_reload(path.with_name('commanders.json'))

    def await_reload(self,state):
        return_prompt.dismiss(self)
        self.report=None
        self.round_id=state.parent.name
        self.prepared_army=None
        self.transfer.clear()
        self.ready='Load '+self.local.info['name'].strip('"')+' in GOH'
        self.note='Open GOH → Conquest → Load. Choose this save, then select Co-op.'
        if self.native_enabled:
            self.ready='Armies merged'
            self.note=''
        token,self.preparing=self.preparing,None
        self.reload_pending=(state,token,None)
        self.next_reload=0
        self.check_reload()

    def check_reload(self):
        if not self.reload_pending or not self.net.connected or not self.other:
            return
        state,token,checkpoint=self.reload_pending
        if not verify_prepared(Save(self.local.path),state):
            self.changed_during_reload(state,token)
            return
        current=self.read_game()
        if not current.session:
            return
        if checkpoint is None or current.session!=checkpoint.session:
            self.reload_pending=(state,token,current)
        elif current.loaded_after(checkpoint,self.local.path):
            prepared=Save(self.local.path)
            if not verify_prepared(prepared,state):
                self.changed_during_reload(state,token)
                return
            self.prepared_army=prepared.digest
            self.reload_pending=None
            self.start_round(state,token,prepared.army)

    def changed_during_reload(self,state,token):
        # The load event can be missed if the game log rolls over. A verified
        # result still belongs to the agreed roster, even without that event.
        found=self.find_result(state)
        if not found:
            self.block_changed_save()
            return
        self.confirm_round(state,token,read_state(state,found[0]),completed=True)
        self.reload_pending=None
        self.detect_result(found)

    def detect_result(self,found):
        self.returned=found
        self.detected=time.monotonic()
        self.ready=self.error=''
        self.note='Checking the completed battle before updating all campaigns.'
        self.render()

    def block_changed_save(self):
        self.merged_until=0
        self.prepared_army=None
        self.transfer.clear()
        self.ready='Prepared save changed'
        self.error='Do not start the battle. The save no longer matches the combined army. Check the session backups.'
        self.reload_pending=None
        if self.net.connected and self.other:
            self.net.out.put_nowait(dict(kind='sync_error',reason=self.error,battle=self.round_id))
        self.render()

    def check_prepared(self,state):
        if not self.prepared_army or self.round_id!=state.parent.name:
            return
        if fingerprint(self.local.path)==self.prepared_army:
            return
        current=Save(self.local.path)
        if verify_prepared(current,state):
            self.prepared_army=current.digest
            self.check_orders(current.army,json.loads(state.read_text(encoding='utf8')))
        elif int(current.info['playedGames'])==int(json.loads(state.read_text('utf8'))['shared']['playedGames'])+1:
            # GOH can replace the lobby save between pending() and this read.
            # Keep the Home request alive while the completed save settles.
            found=self.find_result(state)
            if found:
                self.detect_result(found)
        else:
            self.block_changed_save()

    def check_orders(self,army,meta):
        from joint_orders import intact
        if (meta.get('orders') or meta.get('native')) and not intact(army,meta['roster'],meta.get('native','')):
            self.transfer.stop('GOH changed squad tags. Check ally control manually.')
            self.orders_status='Assignment unverified · tags changed'
            self.render()

    def confirm_round(self,state,token,meta,completed=False):
        self.plan=meta['plan']
        self.legacy=meta['format']!=4
        self.net.out.put_nowait(dict(kind='ready',name=state.parent.name,plan=self.plan,legacy=self.legacy,
                                    revision=self.revision,token=token,snapshot=self.snapshot,completed=completed))
        self.round_id=state.parent.name
        self.preparing=None

    def start_round(self,state,token,combined):
        meta=json.loads(state.read_text(encoding='utf8'))
        self.confirm_round(state,token,meta)
        self.ready='Co-op ready   /   '+self.local.info['name'].strip('"')
        self.merged_until=time.monotonic()+25
        self.note='Select Co-op, choose a map point and start the lobby. Invite your ally on Steam, then launch.'
        if meta.get('native'):
            if self.transfer.active:
                self.note=('Choose a map point and press Confirm to open the co-op lobby.'
                           if self.transfer.active.auto_map else 'Select Co-op, choose a map and start the lobby in GOH.')
                self.orders_status='Registered ally units'
            else:
                self.orders_status='Manual assignment'
                if not self.sandbox:
                    self.transfer.warning='This campaign was loaded manually. Transfer units in GOH.'
            self.check_orders(combined,meta)
        elif meta.get('orders'):
            self.orders_status='Ally tagged · verify control in GOH'
            self.check_orders(combined,meta)
        else:
            self.orders_status='Manual assignment · no matching mod'
        self.render()
        self.release_for_battle()

    def undo(self):
        state=active(self.local,OUT)
        if state:
            self.require_menu()
            self.local=restore(self.local,state)
            self.exit_watch=None
            self.host_prompt=self.host_confirmed=None
            self.reload_pending=None
            self.transfer.clear()
            self.round_id=None
            self.plan=[]
            self.net.out.put_nowait({'kind':'cancelled'})
            self.changed()

    def launch(self):
        self.begin_launch(self.local.info['name'].strip('"') if self.reload_pending else '')

    def begin_launch(self,name,exported=None):
        request=None
        if name and self.reload_pending and not exported:
            self.check_game_mods(self.local,prepared=True)
        if name and self.reload_pending and self.net.connected and self.native_enabled is True:
            state,_,_=self.reload_pending
            if not verify_prepared(Save(self.local.path),state):
                self.block_changed_save()
                return
            if self.transfer.active:
                return
            extra=dict(auto_load=self.automation.auto_load,auto_map=self.automation.auto_map,
                       auto_invite=self.automation.auto_invite)
            if self.party_size>2:
                if not self.net.complete:
                    raise ValueError('Wait for all players to reconnect.')
                extra['allies']=[(s.persona,s.link.peer_steam_id) for s in self.net.seats.values()]
            request=native_bridge.Launch(exported or Save(self.local.path),
                json.loads(state.read_text(encoding='utf8')),self.round_id,self.sandbox,self.ally_name,
                getattr(self.net,'peer_steam_id',0),**extra)
        launch_game()
        if request:
            self.transfer.clear()
            self.transfer.active=request
            self.transfer.warning=request.warning
            self.ready='Opening '+name if request.auto_load else 'Waiting for GOH'
            self.note='Waiting for the GOH main menu…'
            self.render()
            return
        if name and self.reload_pending and self.net.connected:
            self.ready='Load '+name+' in GOH'
            self.note='Open Conquest and load "'+name+'". Joint Command will verify the save.'
            self.render()

    def returning_only(self):
        request=self.transfer.active
        return bool(request and self.role=='host' and self.round_id==request.round_id
                    and (request.returning or request.last and request.last[0]==8))

    def poll_native(self):
        request=self.transfer.active
        if not request:
            return
        if (self.role!='host' or self.round_id!=request.round_id or
                (not self.net.connected or not self.other) and not self.returning_only()):
            self.transfer.clear()
            return
        # Sandbox replaces manager.game_windows for simulated campaigns.
        # Only its explicit Open GOH request may use the real game.
        from goh_window import game_windows as live_windows
        try:
            before=request.ticket
            update=request.update(live_windows,self.read_game)
            if not before and request.ticket and self.reload_pending:
                state,token,_=self.reload_pending
                self.reload_pending=(state,token,request.checkpoint)
            if not update:
                return
            status,message=update
            self.transfer.message=message
            self.transfer.message_until=time.monotonic()+8
            self.note=message
            if status==1 and not request.auto_load:
                self.ready='Load '+request.path.stem+' in GOH'
                self.note='Choose Conquest → Load and select the prepared save.'
            elif status==2 and not request.auto_map:
                self.ready='Open the co-op lobby in GOH'
            elif status==3:
                self.ready='Choose a battle location'
                self.note='Press Confirm in GOH to open the co-op lobby.'
            elif status==4:
                self.ready='Co-op lobby open'
                self.note=message or 'Invite your ally through Steam.'
            elif status==5:
                self.ready='In battle'
            elif status==6:
                self.ready='Opening lobby…'
            elif status==7:
                self.ready='Map selection cancelled'
                self.note='Continue manually in GOH. Automatic transfers are off.'
            elif status==8:
                self.ready='Waiting for the battle result'
                # A player leaving the scoreboard ends squad observation,
                # but does not invalidate the saved campaign or its rewards.
                self.note='Checking the completed GoH save.'
                self.last_check=0
            elif status==9:
                self.ready='Returning to the main menu'
            elif status==10:
                self.ready=''
            if request.done:
                self.transfer.active=None
        except (OSError,ValueError) as exc:
            self.transfer.stop(str(exc))
            if self.reload_pending:
                self.ready='Armies merged'
                self.note='Return to the GOH main menu and retry Open GOH.'
            else:
                self.ready='Check GOH'
                self.note='Continue manually in GOH.'
        self.render()

    def return_menu(self):
        windows=game_windows()
        if not windows:
            return True
        current=self.read_game()
        return (len({w[1] for w in windows})==1 and current.menu and bool(current.session)
                and current.session[2]==self.local.path.parent.parent.name)

    def require_return_menu(self):
        if not self.return_menu():
            raise ValueError('Return to the GOH main menu on this profile to finish the battle.')

    def focus_results(self):
        if self.__dict__.get('tk'):
            if self.page!='Play':
                self.navigate('Play')
            present_results(self)

    def maybe_return_prompt(self):
        if self.exit_watch and self.exit_watch.finishing and game_windows():
            return
        queued=self.role=='host' and self.waiting and not self.net.connected
        if (not self.report or self.round_id or self.planner or self.returned or self.recovery or self.preparing
                or (not queued and (not self.net.connected or self.waiting))):
            return_prompt.dismiss(self)
            return
        if self.prompted_report is self.report or not self.local or (not queued and not self.snapshot):
            return
        day=str(self.report.number)
        if self.local.info['playedGames']!=day:
            return
        if self.role=='guest' and (not self.other or self.other.info['playedGames']!=day):
            return
        if self.role=='host' and not queued and self.local.digest!=self.snapshot:
            return
        self.prompted_report=self.report
        return_prompt.show(self)

    def result_current(self,battle):
        # A sandbox export has two independent files. A late save to the
        # actual GOH slot invalidates the staged copy and its ownership data.
        live=self.game_result(battle)
        return (fingerprint(battle.path)==battle.digest and
                (live is battle or fingerprint(live.path)==live.digest))

    def advance_return(self,now):
        if (not self.returned or not self.detected or self.reviewing or now-self.detected<3
                or now<self.next_return_check):
            return
        self.next_return_check=now+.5
        battle,state=self.returned
        if not self.result_current(battle):
            self.returned=self.detected=None
            self.last_check=0
            return
        if self.round_id!=state.parent.name:
            self.detected=None
            self.render()
            return
        request=self.transfer.active
        if request and request.round_id==self.round_id:
            meta=read_state(state,battle)
            if request.registration and request.registration==meta.get('native') and 'controllers' not in meta:
                ledger=request.observations()
                if ledger:
                    owners=debrief.controllers(battle.army,ledger)
                    atomic_json(state.with_name('control.json'),
                                dict(digest=battle.digest,round=request.registration,owners=owners))
            if not request.returning:
                request.finish(self.game_result(battle))
        if not self.return_menu() or (request and request.returning and not request.done):
            note=('Returning to the GoH main menu. Keep the game open.'
                  if request and request.returning else 'Return to the GOH main menu to finish. You can leave GOH open.')
            if self.note!=note:
                self.note=note
                self.render()
            return
        self.transfer.clear()
        self.recover()

    def game_result(self,battle):
        return battle

    def find_result(self,state):
        return pending(self.local.path.parent,state)

    def recover(self):
        if self.reviewing or not self.returned:
            return
        self.require_return_menu()
        battle,state=self.returned
        meta=read_state(state,battle)
        party.check_size(meta,self.party_size)
        expected=meta['players'][1]['personal']['army']
        identity=state.with_name('ally.id')
        # The prepared manifest, not continued Steam/relay membership, owns
        # the result. Legacy rounds without a durable identity need the peer.
        if self.other is None:
            if not (meta.get('slot') and meta['format']==4 and identity.is_file()
                    and re.fullmatch('[0-9a-f]{64}',identity.read_text())
                    and state.parent.name==self.round_id
                    and (meta.get('revision') if self.party_size==2 else
                         len(meta.get('army_ids',()))==self.party_size-1)):
                self.detected=None
                raise ValueError('Reconnect the original players to verify this battle.')
        elif (self.other.info['army']!=expected or
              (identity.exists() and identity.read_text()!=army_id(self.other))):
            raise ValueError('Ask your original ally to sync their army first.')
        returning,resolved=return_plan(meta,battle.army)
        owners=[]
        if None in resolved:
            self.detected=None
            self.reviewing=True
            peer=self.other
            try:
                self.note='Choose who keeps the unassigned units to finish the battle.'
                self.render()
                self.focus_results()
                owners=debrief_view.choose(self,returning,resolved)
            finally:
                self.reviewing=False
                self.render()
            if owners is None or self.returned!=(battle,state) or self.other is not peer:
                return
        self.require_return_menu()
        if not self.result_current(battle):
            self.returned=self.detected=None
            self.last_check=0
            raise ValueError('GOH updated the result. Checking the new save.')
        paths=split(battle,state,OUT,owners)
        report=debrief.host_report(meta,Save(paths[0]))
        if 'slot' in meta:
            try:
                self.local=complete_return(battle,state,paths,guard=self.require_return_menu)
            except Exception:
                self.returned=None
                self.last_check=0
                raise
        else:
            self.local=Save(install(paths[0],self.local.path.parent))
            state.with_name('returned.txt').write_text(str(paths[1]),encoding='utf8')
        self.report=report
        self.return_preview(meta)
        self.host_confirmed=self.host_prompt=self.detected=None
        self.prepared_army=self.reload_pending=None
        self.round_id=None
        self.plan=[]
        self.result_paths=paths[1:]
        self.waiting=paths[1]
        self.record=state.with_name('returned.txt')
        self.returned=None
        self.transfer.clear()
        self.error=''
        if self.net.connected and (self.other or isinstance(self.net,party.Party)):
            self.send_return()
        else:
            self.ready=''
            self.note='Battle saved. Reconnect to collect pending rewards.'
            self.render()

    def return_preview(self,meta):
        self.balances=peer_card.amounts(self.local.info,self.rules)
        self.local_stages=ally_roster.deployment(self.local)
        self.local_unlocks=ally_roster.unlocked(self.local)
        if not self.report or str(self.report.number)!=self.local.info['playedGames']:
            self.report=debrief.host_report(meta,self.local)

    def resume_return(self):
        """Restore the delivery queue before advertising any new campaign."""
        if self.waiting:
            return
        reconcile(self.local,OUT)
        for record in OUT.glob('Joint */returned.txt'):
            if record.with_name('delivered').exists():
                continue
            meta=json.loads(record.with_name('commanders.json').read_text(encoding='utf8'))
            if meta.get('slot')!=self.local.path.name or meta.get('profile')!=str(self.local.path.parent.resolve()):
                continue
            current=Save(self.local.path)
            if meta['shared'].get('seed')!=current.info['seed']:
                continue
            party.check_size(meta,self.party_size)
            path=Path(record.read_text(encoding='utf8')).resolve()
            if not (path.is_relative_to(OUT.resolve()) and path.is_file() and path.name.startswith('p2 round ')):
                raise ValueError('The pending ally result is missing. Restore the session folder from backup.')
            if self.party_size>2:
                self.result_paths=tuple(s.path for s in party.read_returns(record,self.party_size))
            self.local=current
            self.return_preview(meta)
            self.record,self.waiting=record,path
            self.reload_pending=self.prepared_army=None
            self.returned=self.round_id=self.preparing=None
            self.plan=[]
            self.transfer.clear()
            self.ready=''
            self.note='Reconnect missing players to finish returning their armies.'
            if self.net.connected and (isinstance(self.net,party.Party) or self.other):
                self.send_return()
            self.render()
            return

    def send_return(self):
        self.next_delivery=time.monotonic()+15
        if self.party_size>2:
            return party.send_returns(self)
        identity=self.record.with_name('ally.id')
        if identity.exists() and identity.read_text()!=army_id(self.other):
            raise ValueError('Reconnect the original ally and sync the same army to resume.')
        if self.record.with_name('returns.json').exists():
            saved=party.read_returns(self.record,2,[self.waiting])[0]
        else:
            saved=Save(self.waiting)
        self.remote_stages=ally_roster.deployment(saved)
        self.remote_unlocks=ally_roster.unlocked(saved)
        self.remote_balances=peer_card.amounts(saved.info,self.rules)
        self.return_id=result_id(saved)
        packet=dict(result(saved),battle=self.record.parent.name,result_id=self.return_id,revision=self.revision)
        self.net.out.put_nowait(packet)
        self.ready='Returning your ally’s army…'
        self.note='Keep the session open until your ally receives the result.'
        self.render()

    def acknowledge(self,battle,receipt):
        self.net.out.put_nowait(dict(kind='received',battle=battle,result_id=receipt))
        self.transfer.clear()
        self.preparing=self.round_id=self.recovery=None
        self.plan=[]
        self.sent=False
        self.other=None
        self.ready='Battle saved'
        self.note='Waiting for the next host campaign.'
        self.confirm_sync('Battle saved')

    def event(self,m):
        k=m['kind']
        if isinstance(self.net,party.Party):
            return party.host_event(self,m,OUT,compatible,army_id)
        if k=='seat':
            return party.identify_guest(self,m,OUT)
        if k=='board' and self.role=='guest' and self.party_size>2:
            return party.read_board(self,m)
        if k in ('share_squad','share_reply'):
            if self.party_size>2 and (m.get('target')!=self.seat or type(m.get('sender'))!=int
                    or not 0<=m['sender']<self.party_size or m['sender']==self.seat):
                return
            squad_share.event(self,m,OUT)
            return
        if k=='balances':
            if self.snapshot and self.snapshot==m.get('snapshot'):
                self.remote_balances=peer_card.amounts(m.get('values'),self.rules)
                if (stages:=ally_roster.decode(m.get('stages'))) is not None:
                    self.remote_stages=stages
                    self.remote_unlocks=ally_roster.decode_unlocks(m.get('unlocked'))
                if m.get('status') in ('Ready','Building army','Connected','Choosing faction','Check GoH mods'):
                    self.remote_status=m['status']
                peer_card.refresh(self)
            return
        if k=='connected':
            self.remote_stages=None
            self.remote_status='Connected'
            self.balances=self.remote_balances=self.sent_balances=None
            self.ally_name=''
            self.building=False
            self.connecting=False
            self.error=''
            self.ready_digest=None
            self.syncing=0
            self.watch_key=self.sync_due=None
            self.note='Your ally is connected.'
            if self.role=='host':
                self.resume_return()
                state=active(self.local,OUT)
                if self.waiting:
                    state=self.record.with_name('commanders.json')
                if state:
                    info=json.loads(state.read_text(encoding='utf8'))
                    original=Save(state.parent/'backups'/(info['original']+'.sav'))
                    self.send_campaign(original,state)
                elif fingerprint(self.local.path)==self.local.digest:
                    self.publish()
                else:
                    self.snapshot=None
        elif k=='prepare' and self.role=='guest':
            # A withdrawal may already be on its way to the host. Do not lock a
            # different draft even if it happens to contain the same unit types.
            if (self.sent and self.local and not (self.planner or self.round_id or self.preparing or self.recovery)
                    and m.get('snapshot')==self.snapshot and m.get('revision')==self.revision==self.local.digest
                    and self.local.path.is_file() and fingerprint(self.local.path)==self.revision
                    and self.check_guest_mods(self.other)):
                self.receive_preview(m)
                self.preparing=m['token']
                self.syncing=0
                self.net.out.put_nowait(dict(kind='accepted',token=self.preparing,revision=self.revision))
            else:
                if self.mod_warning:
                    self.sent=False
                    self.syncing=0
                self.net.out.put_nowait(dict(kind='declined',token=m['token']))
        elif k in ('accepted','declined') and self.role=='host':
            if not self.preparing or self.preparing!=m.get('token'):
                return
            if not self.net.connected:
                self.preparing=self.other=None
                return
            if k=='declined' or not self.other or m.get('revision')!=self.revision:
                self.preparing=self.other=None
                self.error='Your ally changed their army. Wait for Ready again.'
            else:
                try:
                    self.commit_pair()
                except Exception:
                    if not self.round_id:
                        self.net.out.put_nowait(dict(kind='cancelled',token=m['token'],reason='prepare'))
                        self.other=None
                    self.preparing=None
                    raise
        elif k=='editing' and self.role=='host' and not (self.round_id or self.waiting or self.returned):
            if m.get('based_on')==self.snapshot:
                self.remote_status='Building army'
                self.building=True
                redraw=bool(self.other or self.preparing)
                self.preparing=None
                self.other=None
                if not redraw:
                    peer_card.refresh(self)
                    return
        elif k=='synced' and self.role=='guest' and self.sent and self.syncing and m.get('snapshot')==self.snapshot and m.get('revision')==self.revision:
            self.confirm_sync('Army received')
            if self.army_message:
                self.refresh_army()
                return
        elif k=='sync_error':
            self.error='Sync failed. '+str(m.get('reason','Try again.'))[:180]
            if self.role=='guest' and m.get('battle') and (self.preparing or self.round_id==m['battle'] or self.recovery==m['battle']):
                self.preparing=None
                self.round_id=m['battle']
                self.ready='Prepared save changed'
                self.note=''
                self.render()
                return
            self.sent=False
            self.syncing=0
        elif k=='version_mismatch':
            self.connecting=False
            self.note=''
            self.error=m['reason']
        elif k=='relay_error':
            self.note='Internet relay unavailable. Retrying… '+m['reason']
            self.error=self.note
        elif k=='lost':
            self.mod_warning=''
            joining=self.__dict__.get('connecting',False)
            if self.role=='guest' and self.party_size>2:
                self.reset_party()
                self.preparing=self.recovery=self.round_id=None
            self.ally_name=''
            self.shown_identity=None
            self.merged_until=0
            self.reload_pending=None
            self.prepared_army=None
            self.preparing=None
            self.ready_digest=None
            self.connecting=False
            self.syncing=0
            self.other=None
            self.sent=False
            self.ready=''
            if not self.returning_only():
                self.transfer.clear()
            if self.role=='host' and self.round_id:
                self.ready='Prepared campaign found'
            self.note=('Could not join. ' if joining else 'Disconnected. Rejoin with the host invitation. ')+m['reason']
            self.error=self.note
        elif k=='army':
            self.error=''
            ally=unpack(m)
            if self.role=='host':
                if self.preparing or self.round_id and self.other:
                    return  # Keep the prepared roster fixed through recovery.
                if m.get('based_on')!=self.snapshot:
                    return  # A newer campaign is already on its way.
                if (m.get('protocol')!=2 or not m.get('revision') or
                        not (self.round_id or self.waiting) and m.get('player_ready') is not True):
                    raise ValueError('Update Joint Command on the client and select Ready.')
                if m.get('rules_id')!=self.rules_id or ally.info['army'] not in self.rules['factions']:
                    raise ValueError('Client army does not match the host catalog.')
            else:
                if self.party_size>2:
                    if m.get('protocol')!=3 or m.get('seat')!=self.seat or m.get('commanders')!=self.party_size:
                        raise ValueError('Unexpected party or commander seat.')
                    ally.commander=self.seat
                elif m.get('protocol')!=2:
                    raise ValueError('Both players need the same version of Joint Command.')
                self.other=None
                self.local=None
                self.preparing=None
                self.recovery=m.get('battle') if m.get('recovery') else None
                self.grant=m.get('grant')
                self.reset_digest=None
                self.sent=False
                self.mod_warning=''
                self.load_rules(ally)
                if self.rules_id!=digest(m.get('catalog')):
                    raise ValueError('Campaign rules differ. Match the GoH version, mod updates and load order on every PC, then reconnect.')
                if not self.recovery:
                    self.check_guest_mods(ally)
                self.rules=m['catalog']
                self.set_factions(ally)
                self.syncing=0
                if not m.get('snapshot'):
                    raise ValueError('Update the host to the latest Joint Command.')
                self.snapshot=m['snapshot']
                self.ready_digest='recovery' if m.get('recovery') else None
                self.watch_key=self.sync_due=None
                self.sent=False
                self.ready=''
                self.plan=[]
                self.local=None
                path=client_path(ally,self.client_folder())
                if path.exists():
                    try:
                        self.local=Save(path)
                        if hasattr(self.net,'announce_faction'):
                            self.net.announce_faction(self.local.info['army'])
                    except (OSError,ValueError,KeyError,BadZipFile):
                        self.error='Waiting for the Client save to finish…'
                if self.recovery:
                    if already_saved(self.local,OUT,self.recovery,m.get('result_id')):
                        self.acknowledge(self.recovery,m['result_id'])
                        self.render()
                        return
                    if not self.local or m.get('revision') and self.local.digest!=m['revision']:
                        raise ValueError('This battle needs the original Client save. Check your profile and backups.')
                    self.receive_preview(m)
                    self.ready='Resuming battle…'
                elif self.local and self.grant is not None:
                    marker=grant_record(path,OUT)
                    if not marker.exists() or json.loads(marker.read_text(encoding='utf8'))!=self.grant:
                        self.reset_digest=self.local.digest
            self.peer_orders=m.get('orders_id','')
            if self.orders_id:
                self.orders_status=('Matching mod · enable last on both PCs' if self.peer_orders==self.orders_id
                                    else 'Manual assignment · mods differ')
            self.ally_name=m.get('display','') if isinstance(m.get('display',''),str) else ''
            self.note='Your ally’s roster is ready.' if self.role=='host' else ('Select Ready in Build Army to sync your army.' if self.local else '')
            if self.role=='host' and self.local:
                state=active(self.local,OUT)
                if self.waiting:
                    state=self.record.with_name('commanders.json')
                if not state and not self.waiting:
                    issue=compatible(self.local,ally,allow_empty_host=bool(self.managed))
                    if issue:
                        raise ValueError(issue)
                if state:
                    expected=json.loads(state.read_text(encoding='utf8')).get('revision')
                    if (expected and expected!=m['revision'] or
                            state.with_name('ally.id').read_text()!=army_id(ally)):
                        raise ValueError('Reconnect the original ally and sync the same army.')
                self.revision=m['revision']
                self.building=False
                self.remote_status='Ready'
                self.remote_balances=peer_card.amounts(ally.info,self.rules)
                self.remote_stages=ally_roster.deployment(ally)
                self.remote_unlocks=ally_roster.unlocked(ally)
                self.other=ally
                self.net.peer_faction=ally.info['army']
                self.net.out.put_nowait(dict(kind='synced',snapshot=self.snapshot,revision=m.get('revision')))
                self.confirm_sync('Army received')
                if self.waiting:
                    self.send_return()
                elif state:
                    found=self.find_result(state)
                    if found:
                        self.round_id=state.parent.name
                        self.detect_result(found)
                    else:
                        self.await_reload(state)
            else:
                self.other=ally
                self.net.peer_faction=ally.info['army']
                self.sent_balances=None
                if self.report and not self.recovery:
                    self.remote_stages=ally_roster.deployment(ally)
                    self.remote_unlocks=ally_roster.unlocked(ally)
                    self.remote_balances=peer_card.amounts(ally.info,self.rules)
                elif not self.recovery:
                    self.remote_stages=self.remote_balances=None
                self.balances=peer_card.amounts(self.local.info if self.local and not self.reset_digest else self.grant,self.rules)
                if self.planner and not self.recovery:
                    self.net.out.put_nowait(dict(kind='editing',based_on=self.snapshot))
        elif k=='cancelled' and self.role=='guest':
            if m.get('token') and m['token']!=self.preparing and not (self.party_size>2 and not self.preparing and not self.round_id):
                return
            self.transfer.clear()
            self.preparing=self.recovery=None
            self.round_id=None
            self.ready=''
            self.sent=False
            self.ready_digest=None
            self.note={'prepare':'The host could not prepare the save. Check the host error and select Ready again.',
                       'timeout':'Army confirmation timed out. Select Ready again.'}.get(m.get('reason'),'The host undid the battle.')
            self.error=self.note
        elif k=='ready' and self.role=='guest' and self.sent:
            if self.party_size>2 and m['name']==self.round_id and m.get('revision')==self.revision:
                return
            if (m.get('revision')!=self.revision or m.get('snapshot')!=self.snapshot
                    or not (self.preparing and self.preparing==m.get('token') or self.recovery==m['name'])):
                raise ValueError('The host prepared another roster. Reconnect to verify the battle.')
            self.preparing=None
            self.report=None
            self.round_id=m['name']
            self.plan=m['plan']
            self.legacy=m.get('legacy',True)
            self.transfer.clear()
            if m.get('completed'):
                self.ready='Battle complete'
                self.note='Waiting for the host to return all armies.'
            else:
                self.ready='Accept your host’s Steam invite'
                self.note='The host calls in each stage. Check control of your squads after they arrive.'
        elif k=='result' and self.role=='guest':
            if already_saved(self.local,OUT,m.get('battle'),m.get('result_id')):
                self.net.out.put_nowait(dict(kind='received',battle=m['battle'],result_id=m['result_id']))
                return
            if (not self.sent or not self.local or self.planner or not m.get('battle')
                    or m['battle']!=(self.round_id or self.recovery)
                    or m.get('revision')!=self.revision or self.local.digest!=self.revision):
                raise ValueError('This result does not match the prepared battle and roster.')
            saved=unpack(m)
            name=saved.info['name'].strip('"')
            if (not re.fullmatch(rf'P{self.seat+1 if self.party_size>2 else 2} Round \d+ [0-9a-f]{{8}}',name)
                or saved.info['seed']!=self.local.info['seed']
                or saved.info['army']!=self.local.info['army']
                or int(saved.info['playedGames'])!=int(self.local.info['playedGames'])+1):
                raise ValueError('Unexpected result. Check the commander and round.')
            report=debrief.report(self.local.info,self.local.army,saved,resources=peer_card.resource_keys(self.rules))
            self.local=save_result(self.local,saved,OUT,m['battle'],m['result_id'])
            self.report=report
            self.balances=peer_card.amounts(self.local.info,self.rules)
            self.acknowledge(m['battle'],m['result_id'])
        elif k=='received' and self.role=='host' and self.waiting:
            if not self.return_id or m.get('result_id')!=self.return_id or m.get('battle')!=self.record.parent.name:
                return
            party.check_size(json.loads(self.record.with_name('commanders.json').read_text('utf8')),2)
            self.record.with_name('delivered').touch()
            self.confirm_sync('Battle saved')
            self.waiting=self.return_id=None
            self.other=None
            self.ready=''
            self.watch_key=self.sync_due=None
            self.snapshot=None
            # The guest cleared its campaign while acknowledging the result.
            # Send the next round now. Opening Build Army pauses the file watcher.
            if self.net.connected:
                self.publish()
                return
            self.note='Battle saved. Build Army when you’re ready.'
        self.render()
        if k=='ready' and self.round_id:
            self.release_for_battle(completed=m.get('completed',False))

    def finish_setup(self):
        if native_runtime.disabled(OUT):
            return
        if game_started():
            self.after(4000,self.finish_setup)
            return
        self.setup_notice,pending=native_runtime.provision(game_root(),OUT)
        if pending:
            self.after(4000,self.finish_setup)
        else:
            self.native_enabled=native_runtime.available(game_root())
            self.render()

    def poll_results(self,now):
        if self.exit_watch:
            watch=self.exit_watch
            if self.round_id and self.round_id!=watch.round_id:
                self.exit_watch=None
            else:
                watch.poll(now)
                if watch.done or (not self.round_id and not watch.playing):
                    self.exit_watch=None
        if not self.local or self.role!='host':
            return
        if self.waiting:
            if now>=self.next_delivery and self.net.connected and (
                    self.other or isinstance(self.net,party.Party) and
                    any(s.roster and s.joined and s.link.connected and
                        not self.record.with_name(f'delivered-{i}').exists()
                        for i,s in self.net.seats.items())):
                self.send_return()
            return
        if not self.returned and now>=self.last_check+(1 if self.round_id else 4):
            self.last_check=now
            self.resume_return()
            if self.waiting:
                return
            state=active(self.local,OUT)
            if state:
                found=self.find_result(state)
                if found:
                    self.detect_result(found)
                else:
                    self.check_prepared(state)
        self.advance_return(now)

    def poll(self):
        try:
            self.detect_host()
            if isinstance(self.net,party.Party):
                self.net.flush()
            if self.party_size==2 and self.net.connected and self.page=='Play':
                identity=peer_card.identity(self.net)
                if self.shown_identity is None or identity[0]!=self.shown_identity[0]:
                    self.render()
                elif identity!=self.shown_identity:
                    peer_card.update_flag(self,1,identity[1])
                    if self.roster_views:
                        self.roster_views[1].refresh()
                    self.shown_identity=identity
            while not self.net.events.empty():
                msg=self.net.events.get_nowait()
                try:
                    self.event(msg)
                except Exception as exc:
                    if isinstance(self.net,party.Party) and '_seat' in msg:
                        link=self.net.seats[msg['_seat']].link
                        if link.connected:
                            self.net.seats[msg['_seat']].enqueue(dict(kind='sync_error',reason=str(exc)[:180]))
                    elif msg.get('kind') in ('army','result') and self.net.connected:
                        self.net.out.put_nowait(dict(kind='sync_error',reason=str(exc) if isinstance(exc,ValueError) else 'The other player could not apply the update.'))
                    raise
            if self.role=='host' and self.preparing and time.monotonic()>self.prepare_until:
                if isinstance(self.net,party.Party):
                    party.cancel(self,'timeout')
                else:
                    self.net.out.put_nowait(dict(kind='cancelled',token=self.preparing,reason='timeout'))
                    self.preparing=self.other=None
                self.error='Army confirmation timed out. Ask your ally to select Ready again.'
                self.render()
            # Keep the live request leased even while GOH is rewriting a slot.
            self.poll_native()
            if self.reload_pending and time.monotonic()>=self.next_reload:
                self.next_reload=time.monotonic()+0.5
                self.check_reload()
            if self.syncing and time.monotonic()-self.syncing>45:
                self.sent=False
                self.syncing=0
                self.error='Waiting for host confirmation. Retrying automatically…'
                self.sync_due=time.monotonic()+2
                self.render()
            self.poll_results(time.monotonic())
            self.auto_sync(time.monotonic())
            self.maybe_return_prompt()
            if self.net.connected and self.snapshot and not (self.round_id or self.waiting or self.returned or self.recovery):
                if self.planner and not self.planner.testing:
                    self.balances=peer_card.amounts(self.planner.model.info,self.rules)
                stages,unlocks=ally_roster.local_preview(self)
                update=(self.balances,peer_card.status(self),stages,unlocks)
                if update!=self.sent_balances and not self.net.out.full():
                    self.net.out.put_nowait(dict(kind='balances',snapshot=self.snapshot,values=self.balances,status=update[1],stages=stages,unlocked=unlocks))
                    self.sent_balances=update
                    peer_card.refresh(self)
            if isinstance(self.net,party.Party) and self.net.connected:
                party.update_board(self)
            self.auto_prepare(time.monotonic())
            if self.overlay:
                try:
                    self.overlay.tick(self)
                except OSError as exc:
                    self.overlay.close()
                    self.overlay=None
                    self.error=f'Lobby overlay unavailable. {exc}'
                    self.render()
        except Exception as e:
            self.error=str(e)
            self.render()
        finally:
            self.after(100,self.poll)

    def export_mod(self):
        from tkinter import filedialog
        from joint_orders import build
        save=self.local if self.role=='host' else self.other
        folder=filedialog.askdirectory(parent=self,title='Export JointCommand to a private test folder')
        if folder:
            path=build(game_root(),save.info.get('mods') if save else None,Path(folder))
            messagebox.showinfo('JointCommand',f'Built {path}\nUse matching copies on both PCs. Enable last. Keep custom mission builds private.',parent=self)

    def help(self,root):
        load='Click Open GOH.'
        if not self.native_enabled or not self.automation.auto_load:
            load+=' Load the prepared save in Conquest.'
        if not self.native_enabled or not self.automation.auto_map:
            load+=' Select Co-op, choose a map and start the lobby.'
        else:
            load+=' Choose a map and click Confirm.'
        if self.native_enabled and self.automation.auto_invite:
            load+=' Joint Command invites your Steam friends in this party.'
        else:
            load+=' Invite your party through Steam.'
        army='Open Build Army, build your army as you normally would in GoH and click Ready.'
        guides={
            'host':('Choose Host → New campaign, select 2–4 players including yourself, then click Continue.',
                    'Use Copy code and send the code to each friend.',army,load,
                    'Check that everyone has joined before starting.'),
            'guest':('Choose Join, paste the code and click Connect. Pick your faction.',
                     army,'Accept the host’s Steam invite.'),
        }
        tabs=self.frame(root,fill='x')
        body=self.frame(root,PANEL,pad=10,fill='x',pady=(self.u(10),0))
        def select(role):
            self.help_role=role
            for parent in (tabs,body):
                for child in parent.winfo_children():
                    child.destroy()
            for key,title in [('host','Host'),('guest','Client')]:
                self.button(tabs,title,lambda k=key:select(k),key==role)
            self.label(tabs,'HOW TO PLAY',22,TEAL,True,'right')
            for i,step in enumerate(guides[role],1):
                row=self.frame(body,fill='x',pady=self.u(3))
                self.label(row,str(i).zfill(2),15,TEAL,True,'left')
                self.label(row,step,15,INK,True,'left',wrap=522,padx=self.u(10))
        select(self.help_role)

if __name__=='__main__':
    user.SetProcessDPIAware()
    if len(sys.argv)==2 and sys.argv[1] in ('--install-runtime','--remove-runtime'):
        sys.exit(native_runtime.setup(game_root(),OUT,
                                      remove=sys.argv[1]=='--remove-runtime'))
    if '--sandbox' in sys.argv or '--sandbox-smoke' in sys.argv:
        from ui_sandbox import run
        run(sys.modules[__name__],smoke='--sandbox-smoke' in sys.argv,demo='--demo' in sys.argv)
        sys.exit(0)
    setup_pending=False
    if not any(arg.endswith('-smoke') for arg in sys.argv[1:]):
        try:
            Manager.setup_notice,setup_pending=native_runtime.provision(game_root(),OUT)
        except (OSError,ValueError) as exc:
            Manager.setup_notice=f'Could not locate GOH. {exc}'
    app=Manager()
    if setup_pending:
        app.after(4000,app.finish_setup)
    if '--campaign-smoke' in sys.argv:
        from campaign_dialog import CampaignDialog
        with tempfile.TemporaryDirectory() as tmp:
            app.profiles=['123']
            app.profile.set('123')
            dialog=CampaignDialog(app,Path(tmp),Path(tmp),game_root(),False)
            from campaign_names import WORDS
            assert dialog.name.get() in {'JC-'+word for word in WORDS}
            dialog.actions['region','west'][-1]()
            assert dialog.enemies==['usa'] and len(dialog.sizes)==4
            dialog.destroy()
            assert fingerprint(native_runtime.PACKAGE/'JointCommandRuntime.dll')==native_runtime.RUNTIME_HASH
        app.shutdown()
        sys.exit(0)
    if '--party-smoke' in sys.argv:
        from conquest import Army
        with tempfile.TemporaryDirectory() as tmp:
            HOME=Path(tmp)
            OUT=HOME/'Joint Command'
            app.profile.set('100')
            sample=Save.__new__(Save)
            sample.files={}
            info=dict(army='ger',enemyArmy='rus',resources='3',seed='42',mp='1200',rp='10',ap='1200',sp='5',
                      gameVersion='"fixture"',version='9',mapPoints='{}',playedGames='0')
            for count in (3,4):
                app.party_size=count
                app.local=Save(sample.write(HOME,'Party'+str(count),info,Army()))
                app.managed=HOME/'profiles'/'100'/'campaign'/app.local.path.name
                app.party_key=client_name(app.local)
                app.load_rules(app.local)
                party.start(app,OUT,'127.0.0.1')
                app.render()
                app.update_idletasks()
                assert len(app.party_seats.rows)==count and len(app.net.seats)==count-1
                assert app.rules['economy']['caps'][0]==60/count
                guests=[Session() for _ in range(count-1)]
                try:
                    for i,guest in enumerate(guests):
                        guest.identity=lambda campaign,i=i:party.guest_identity(OUT/'Identities'/str(101+i),campaign)
                        guest.join(app.invite)
                    deadline=time.monotonic()+8
                    while not app.net.all_connected:
                        assert time.monotonic()<deadline,'Shared lobby did not fill'
                        if app.net.events.empty():
                            time.sleep(.01)
                        else:
                            app.event(app.net.events.get_nowait())
                    seats=set()
                    for guest in guests:
                        assert guest.events.get(timeout=5)['kind']=='connected'
                        seat=guest.events.get(timeout=5)['seat']
                        assert guest.events.get(timeout=5)['seat']==seat
                        seats.add(seat)
                    assert seats==set(range(1,count))
                finally:
                    for guest in guests:
                        guest.close()
                    app.leave()
        app.shutdown()
        sys.exit(0)
    if '--host-smoke' in sys.argv:
        with tempfile.TemporaryDirectory() as tmp:
            from conquest import Army
            OUT=Path(tmp)/'joint'
            sample=Save.__new__(Save)
            sample.files={}
            sample.info=dict(army='ger',enemyArmy='rus',resources='1',seed='42',mp='900',rp='6',ap='1000',sp='3',
                gameVersion='"fixture"',version='9',mapPoints='{}',playedGames='0')
            app.local=Save(sample.write(Path(tmp),'Host',sample.info,Army()))
            app.open_host_planner()
            b=app.planner.model
            assert b.info['mp']=='450' and b.economy['caps'][0]==30
            b.recruit('squad_sicherung_con(ger)',1)
            app.finish_planning(app.planner,True)
            assert app.host_confirmed and not Save(app.local.path).army.rows
        app.shutdown()
        sys.exit(0)
    if '--offline-smoke' in sys.argv:
        app.switch('guest')
        app.code.set('1')
        app.connect()
        editor=app.planner
        if '--viewer-smoke' in sys.argv:
            for key in ('squad_sicherung_con(ger)','tiger1h'):
                editor.selected='store',key
                editor.refresh()
                assert editor.preview_visible,editor.preview_error
                def next_frame():
                    until=time.monotonic()+15
                    while time.monotonic()<until:
                        image=editor.render_model()
                        if image is not None and editor.frame_key[2]==editor.angle:
                            return image.tobytes()
                        time.sleep(.01)
                    raise TimeoutError(key)
                first=next_frame()
                editor.angle+=.5
                assert first!=next_frame()
            editor.tree()
            editor.offset['tree']=500
            editor.scroll_tree()
            editor.cancel()
        editor.selected='store','single_officer(ger)'
        editor.recruit()
        editor.move(1)
        editor.update()
        app.finish_planning(editor,True)
        app.connect()
        assert app.planner.model.info['mp']=='1140' and app.planner.model.used(1)==2
        assert not app.net.connected and app.local is None
        app.planner.cancel()
        app.shutdown()
        sys.exit(0)
    if '--builder-smoke' in sys.argv:
        app.switch('guest')
        app.other=Save.__new__(Save)
        app.other.info=dict(army='ger',enemyArmy='rus',resources='3',seed='42',mp='1200',rp='10',ap='1200',sp='5',
            gameVersion='"fixture"',version='9',mapPoints='{}',playedGames='0')
        app.other.files={}
        app.load_rules(app.other)
        app.set_factions(app.other)
        with tempfile.TemporaryDirectory() as tmp:
            OUT=Path(tmp)
            app.other.path=OUT/'fixture.sav'
            app.grant=initial_grant(app.other,OUT)
            app.client_folder=lambda:OUT/'client'
            app.build_army()
            editor=app.planner
            editor.selected='store','squad_sicherung_con(ger)'
            editor.recruit()
            editor.move(1)
            editor.update()
            assert editor.images and editor.model.used(1)==11
            app.finish_planning(editor,False)
            assert Save(app.local.path).info['mp']=='526'
        app.shutdown()
        sys.exit(0)
    if '--smoke' in sys.argv:
        assert app.title().startswith(APP_TITLE)
        app.switch('guest')
        assert app.local is None
        app.switch('host')
        app.navigate('Settings')
        app.update_idletasks()
        assert app.page=='Settings' and app.canvas.winfo_ismapped()
        app.navigate('Play')
        # Exercise the actual entry point, where setup used to shadow the
        # completed-battle lookup after imports and sandbox tests had passed.
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            app.local=SimpleNamespace(path=Path(tmp)/'unused.sav')
            assert app.find_result(Path(tmp)/'commanders.json') is None
            app.local=None
        assert 'transfer' not in sys.modules and 'handoff' not in sys.modules
        assert isinstance(app.transfer,native_bridge.Session)
        assert (game_root()/'resource/interface/pages.pak').is_file()
        app.after(300,app.destroy)
    app.mainloop()
