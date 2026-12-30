"""Shared menu styling for Joint Command and the client planner."""
import ctypes
import tkinter as tk
import menu_icons
from menu_motion import tint
from goh_ui import menu_action

BG = '#100e0d'
PANEL = '#211a16'
INK = '#f1e9dc'
DIM = '#c4b9a9'
ACCENT = '#efbf83'
EDGE = '#42352a'
GOLD = '#ffba69'
RULE = '#846b50'


def grey_title_bar(event):
    """Apply the planner's Windows caption to each new or remapped window."""
    window=event.widget
    if not isinstance(window,(tk.Tk,tk.Toplevel)) or not hasattr(ctypes,'windll'):
        return
    hwnd=ctypes.c_void_p(int(window.wm_frame(),0))
    if hwnd.value:
        # Immersive dark mode, caption colour and text colour.
        for attr,color in ((20,0),(35,0xf4f4f4),(36,0x202020)):
            value=ctypes.c_uint(color)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd,attr,ctypes.byref(value),4)


def font(self, size, bold=False):
    if size >= 22:
        return ('Bahnschrift Condensed', -self.u(size), 'bold')
    return ('Bahnschrift' if bold else 'Consolas', -self.u(size))


def faction_flag(app,widget,code):
    from io import BytesIO
    from zipfile import ZipFile,BadZipFile
    from PIL import Image,ImageTk
    files=getattr(app,'resources',None)
    if not files or not code:
        return
    from campaign_labels import flag_paths
    def draw(data):
        with Image.open(BytesIO(data)) as source:
            image=source.convert('RGBA')
        box=image.getbbox()
        if not box:
            return False
        image=image.crop(box)
        scale=min(app.u(34)/image.width,app.u(20)/image.height)
        image=image.resize(tuple(max(1,round(n*scale)) for n in image.size),Image.Resampling.LANCZOS)
        widget.flag=ImageTk.PhotoImage(image,master=widget)
        widget.configure(image=widget.flag,compound='left',text='  '+widget['text'])
        return True
    try:
        keys=flag_paths(files,code)
        for key in keys:
            if key in files.files and draw(files.read(key)):
                return
        with ZipFile(files.layers[0]/'interface/pages.pak') as pages:
            for key in keys:
                if key in pages.NameToInfo and draw(pages.read(key)):
                    return
    except (OSError,ValueError,KeyError,BadZipFile,Image.DecompressionBombError):
        pass  # Custom factions can always fall back to their name.


def build_row(app,row,command,names):
    heading=app.frame(row,fill='x',pady=app.u(4))
    app.button(heading,'Build Army',command,True,'right')
    code=app.local.info['army']
    name=names.get(code,code)
    label=app.label(heading,name.upper(),23,ACCENT,True,'left',wrap=300)
    faction_flag(app,label,code)


def faction_row(app, row):
    """Highlight the local faction separately from the connected player."""
    heading = app.frame(row, fill='x', pady=app.u(4))
    app.button(heading, 'Build Army', app.build_army, True, 'right')
    app.label(heading, 'Nation:', 23, ACCENT, True, 'left', wrap=300)
    choices = app.frame(row, fill='x', pady=app.u(4))
    columns=4
    tiles = {}
    def select(name):
        changed=app.faction.get()!=name
        app.faction.set(name)
        if changed:
            from peer_card import update_flag
            update_flag(app,0,app.factions[name])
            app.net.announce_faction(app.factions[name])
        for option, (frame, marker, control) in tiles.items():
            chosen = option == name
            frame.configure(bg=ACCENT if chosen else RULE)
            marker.configure(bg=GOLD if chosen else BG)
            control.configure(bg='#30231b' if chosen else BG, fg=ACCENT if chosen else INK)
    if len(app.factions)>8 or any(len(name)>24 for name in app.factions):
        flag=tk.Label(choices,bg=BG,text='')
        flag.pack(side='left')
        selection=tk.StringVar(choices,value=app.faction.get())
        box=app.combo(choices,selection,list(app.factions),width=44)
        box.pack_configure(fill='x',expand=True)
        def change(event=None):
            select(selection.get())
            flag.configure(image='',text='')
            faction_flag(app,flag,app.factions[selection.get()])
        box.bind('<<ComboboxSelected>>',change)
        change()
        return
    for index, (name, code) in enumerate(app.factions.items()):
        choices.columnconfigure(index%columns, weight=1, uniform='armies')
        frame = tk.Frame(choices, padx=1, pady=1)
        frame.grid(row=index//columns, column=index%columns, sticky='nsew', padx=app.u(2), pady=app.u(2))
        marker = tk.Frame(frame, width=app.u(4))
        marker.pack(side='left', fill='y')
        short = {'United States':'USA','Soviet Union':'USSR'}.get(name,name)
        control = tk.Button(frame, text=short, cursor='hand2', font=app.font(15, True),
                            relief='flat', bd=0, pady=app.u(6), activebackground=EDGE,
                            activeforeground=INK, command=menu_action(app.art_root,lambda n=name:select(n)))
        control.configure(wraplength=app.u(87),padx=app.u(2))
        faction_flag(app,control,code)
        control.pack(fill='both', expand=True)
        control.bind('<Return>', lambda e:e.widget.invoke())
        tiles[name] = frame, marker, control
    select(app.faction.get())


def button(self, parent, text, cmd, primary=False, side='left'):
    border = ACCENT if primary else RULE
    outline = tk.Frame(parent, bg=border, padx=1, pady=1)
    outline.pack(side=side, padx=self.u(3))
    if primary:
        tk.Frame(outline, width=self.u(4), bg=GOLD).pack(side='left', fill='y')
    base = '#2c211b' if primary else '#191512'
    invoke=menu_action(self.art_root,lambda:self.safe(cmd))
    control = tk.Button(outline, text=text, command=invoke,
                        cursor='hand2', bg=base, fg=INK, activebackground='#57391e',
                        activeforeground='white', relief='flat', bd=0,
                        highlightthickness=0, font=self.font(16),
                        padx=self.u(14), pady=self.u(7))
    menu_icons.attach(control, text, self.u, ACCENT)
    control.pack(fill='both', expand=True)
    def highlight(event):
        lit = event.type in (tk.EventType.Enter, tk.EventType.FocusIn)
        if text in ('Host','Join'):
            outline.configure(bg=GOLD if lit else border)
            control.configure(bg='#392a1e' if lit else base)
            return
        tint(outline,bg=GOLD if lit else border)
        tint(control,bg='#392a1e' if lit else base)
    for event in ('<Enter>', '<Leave>', '<FocusIn>', '<FocusOut>'):
        control.bind(event, highlight)
    import menu_warmup
    menu_warmup.bind(self,control,text,invoke)
    control.bind('<Return>', lambda event:control.invoke())
    return control
