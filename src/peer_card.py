"""The connected commander, from the perspective of the local player."""
import tkinter as tk
from PIL import Image, ImageTk
from conquest_menu import INK, DIM, ACCENT, EDGE, RULE, PANEL
from peer_profile import SIZE, display_name
from capacity import display_points
import re
from functools import lru_cache
from app_paths import SCREENSHOTS

from conquest import RESOURCES as KEYS, resource_keys


def amounts(info,rules=None):
    keys=resource_keys(rules)
    if isinstance(info,dict) and all(re.fullmatch(r'-?\d{1,12}(?:\.\d{1,12})?',str(info.get(k))) for k in keys):
        return {k:str(info[k]) for k in keys}


@lru_cache(maxsize=1)
def icons():
    from planner import SPRITES
    from goh_ui import RESOURCE_STRIP
    strip=SCREENSHOTS/'packed/resource-strip.png'
    if strip.is_file():
        x,y=RESOURCE_STRIP[:2]
        with Image.open(strip) as image:
            return {key:image.crop((l-x,t-y,r-x,b-y)) for key,(l,t,r,b) in SPRITES.items()}
    path=next(SCREENSHOTS.glob('*/Army_Preparation (2).png'),None)
    if path:
        with Image.open(path) as image:
            return {key:image.crop(SPRITES[key]) for key in (*KEYS,'cp')}
    return {}


def resource_icon(app,cell,key):
    if key in icons():
        icon=tk.Label(cell,bg=cell['bg'],bd=0)
        icon.photo=ImageTk.PhotoImage(icons()[key].resize((app.u(17),app.u(19)),Image.Resampling.LANCZOS),master=icon)
        icon.configure(image=icon.photo)
        icon.pack(side='left',padx=(0,app.u(5)))


def identity(net):
    return getattr(net,'peer_profile',None),getattr(net,'peer_faction',None)


def status(app):
    if app.waiting or app.returned:
        return 'Battle saved'
    if app.round_id:
        return 'Co-op ready'
    if getattr(app,'mod_warning',''):
        return 'Check GoH mods'
    if app.planner:
        return 'Building army'
    if (app.host_confirmed if app.role=='host' else app.sent):
        return 'Ready'
    if app.role=='guest' and not app.local:
        return 'Choosing faction'
    return 'Connected'


def update_flag(app,index,army):
    if app.__dict__.get('party_size',2)>2:
        from party_lobby import refresh
        refresh(app)
        return
    from conquest_menu import faction_flag
    label=app.card_states[index]
    label.configure(image='',text=label['text'].lstrip())
    faction_flag(app,label,army)


def refresh(app):
    if app.__dict__.get('party_size',2)>2:
        from party_lobby import refresh
        refresh(app)
        return
    if not app.__dict__.get('card_states') or not app.card_states[0].winfo_exists():
        return
    for roster in app.roster_views:
        roster.refresh()
    for index,values in enumerate((app.balances,app.remote_balances)):
        label=app.card_states[index]
        text=app.remote_status if index else status(app)
        label.configure(text=('  ' if label['image'] else '')+text,fg='#98ce9d' if text=='Ready' else DIM)
        for key in resource_keys(getattr(app,'rules',None)):
            app.card_values[index,key].configure(text=' '+(display_points(values[key]) if values and key in values else '…'))


def local_portrait(app):
    from peer_profile import local_profile,decode_profile
    if not hasattr(app,'self_profile'):
        try:
            app.self_profile=decode_profile(local_profile())
        except Exception:
            app.self_profile=('',None)
    return app.self_profile


def cards(app,root,show_rosters=False):
    app.card_states=[]
    app.card_values={}
    profile,side=identity(app.net)
    row=app.frame(root,fill='x',pady=app.u(10))
    for col in range(2):
        row.columnconfigure(col,weight=1,uniform='player')
        mine=col==0
        host=mine==(app.role=='host')
        name,pixels=local_portrait(app) if mine else profile or ('',None)
        name=name or ('You' if mine else display_name(app.ally_name) or 'Ally')
        army=app.local.info['army'] if mine and app.local else (app.faction.get() if mine else side)
        if mine and not app.local:
            army=app.factions.get(army,'')
        if not mine and app.other:
            army=app.other.info['army']
        values=app.balances if mine else app.remote_balances
        state=status(app) if mine else app.remote_status
        if not mine and (app.round_id or app.waiting or app.returned):
            state=status(app)
        player_card(app,row,col,name,pixels,mine,host,army,state,values,show_rosters)


def player_card(app,row,index,name,pixels,mine,host,army,state,values,show_rosters,*,preview=None):
    """A commander and their army occupy one cell, in seat order for parties."""
    from conquest_menu import faction_flag
    card=tk.Frame(row,bg=PANEL,padx=app.u(12),pady=app.u(11),highlightthickness=1,highlightbackground=RULE)
    card.grid(row=index//2,column=index%2,sticky='nsew',pady=(app.u(10) if index>=2 else 0,0),
              padx=(app.u(5),0) if index%2 else (0,app.u(5)))
    top=app.frame(card,fill='x')
    size=app.u(48)
    avatar=tk.Canvas(top,width=size,height=size,bg=EDGE,highlightthickness=0)
    avatar.pack(side='left',padx=(0,app.u(10)))
    if pixels:
        image=Image.frombytes('RGB',(SIZE,SIZE),pixels).resize((size,size),Image.Resampling.LANCZOS)
        avatar.photo=ImageTk.PhotoImage(image,master=avatar)
        avatar.create_image(0,0,anchor='nw',image=avatar.photo)
    else:
        avatar.create_text(size//2,size//2,text=name[0].upper(),fill=ACCENT,font=app.font(26,True))
    info=app.frame(top,fill='x',expand=True)
    heading=app.frame(info,fill='x')
    if host:
        tk.Label(heading,text='HOST',fg=ACCENT,bg='#493323',font=app.font(11,True),
                 padx=app.u(5),pady=app.u(2)).pack(side='right')
    if mine and name!='You':
        tk.Label(heading,text='YOU',fg=DIM,bg=PANEL,font=app.font(11,True)).pack(side='right',padx=app.u(3))
    title=tk.Label(heading,text=name,bg=PANEL,fg=INK,font=app.font(17,True),anchor='w',width=1,padx=0,pady=0)
    title.pack(side='left',fill='x',expand=True)
    def trim(e,label=title,full=name):
        from tkinter.font import Font
        font=Font(root=label,font=label['font'])
        s=full
        while s and font.measure(s+('…' if s!=full else ''))>e.width-2:
            s=s[:-1]
        label.configure(text=s+('…' if s!=full else ''))
    title.bind('<Configure>',trim)
    line=app.frame(info,fill='x',pady=(app.u(3),0))
    state_label=app.label(line,state,14,'#98ce9d' if state=='Ready' else DIM,side='left')
    app.card_states.append(state_label)
    state_label.army=army
    if army:
        faction_flag(app,state_label,army)
    app.frame(card,EDGE,fill='x',pady=app.u(9)).configure(height=1)
    grid=app.frame(card,fill='x')
    for i,key in enumerate(resource_keys(getattr(app,'rules',None))):
        grid.columnconfigure(i%2,weight=1,uniform='resource')
        cell=tk.Frame(grid,bg=PANEL)
        cell.grid(row=i//2,column=i%2,sticky='ew',pady=app.u(2))
        resource_icon(app,cell,key)
        app.label(cell,key.upper(),13,DIM,side='left')
        app.card_values[index,key]=app.label(cell,' '+(display_points(values[key]) if values and key in values else '…'),17,INK,True,'left')
    if show_rosters:
        from ally_roster import Roster
        roster=Roster(card,app,mine,preview,seat=index)
        roster.pack(fill='x',pady=(app.u(9),0))
        app.roster_views+= (roster,)
    return card
