"""Inline squad transfer prompt inside the existing army editor."""
import tkinter as tk
from PIL import Image, ImageTk

from conquest_menu import ACCENT, BG, EDGE, INK, PANEL, RULE
from goh_ui import ACTION, GOLD, ui_sound
from peer_profile import SIZE, display_name


def recipients(app):
    """Read the current roster at the point of transfer, in seat order."""
    if getattr(app,'party_size',2)==2:
        name,pixels=app.net.peer_profile or ('',None)
        return {int(app.role=='host'):(name or display_name(app.ally_name) or 'Ally',pixels)}
    players={}
    for seat,member in enumerate(app.party_members()):
        if seat==app.seat or not member['connected']:
            continue
        if app.role=='host':
            profile=app.net.seats[seat].link.peer_profile
        else:
            profile=app.net.peer_profile if seat==0 else None
        name=display_name(member['name']) or f'Player {seat+1}'
        players[seat]=(name,profile[1] if profile else None)
    return players


def confirm(editor,names,receiving=False,*,sender=None):
    """Return the chosen seat on send, True on acceptance, or None on cancel."""
    app=editor.owner
    if editor.share_panel is not None:
        return None
    choices=recipients(app)
    if receiving and sender is not None:
        choices={sender:choices[sender]} if sender in choices else {}
    if not choices:
        raise ValueError('No teammates are connected. Try again when they rejoin.')
    session=app.net
    scale=min(app.scale,editor.area.winfo_width()/600,editor.area.winfo_height()/380)
    def u(n):
        return max(1,round(n*scale))
    panel=tk.Frame(editor.area,bg=BG,highlightbackground=EDGE,highlightthickness=u(2),
                   padx=u(16),pady=u(14))
    editor.share_panel=panel
    panel.place(relx=.5,rely=.5,anchor='center')
    accepted=None
    def finish(ok):
        nonlocal accepted
        accepted=ok
        panel.destroy()
        ui_sound(editor.files.layers[0])

    question=('Accept ' if receiving else 'Send ')+names+(' from' if receiving else ' to')
    # Use the same typeface and action border as the builder toolbar.
    title=ImageTk.PhotoImage(editor.skin.face(question.upper(),ACTION,u(21),INK,u(470)),master=panel)
    tk.Label(panel,image=title,bg=BG,anchor='w').pack(fill='x')
    tk.Frame(panel,height=u(1),bg=EDGE).pack(fill='x',pady=u(10))
    size=u(48)
    rows=[]
    for seat,(name,pixels) in choices.items():
        if pixels:
            avatar=Image.frombytes('RGB',(SIZE,SIZE),pixels).resize((size,size),Image.Resampling.LANCZOS)
        else:
            from PIL import ImageDraw, ImageFont
            avatar=Image.new('RGB',(size,size),EDGE)
            ImageDraw.Draw(avatar).text((size//2,size//2),name[0].upper(),fill=ACCENT,
                                        font=ImageFont.load_default(size=u(25)),anchor='mm')
        photo=ImageTk.PhotoImage(avatar,master=panel)
        row=tk.Button(panel,text=f'  P{seat+1}  {name}',image=photo,compound='left',anchor='w',
                      font=('Bahnschrift',-u(19)),fg=INK,bg=PANEL,relief='flat',bd=0,
                      activebackground=EDGE,activeforeground=INK,padx=u(9),pady=u(7),
                      highlightthickness=0,cursor='hand2',command=lambda i=seat:finish(i))
        row.photo=photo
        row.pack(fill='x',ipadx=u(4),pady=u(2))
        row.bind('<Enter>',lambda e:e.widget.configure(bg=RULE,fg=ACCENT))
        row.bind('<Leave>',lambda e:e.widget.configure(bg=PANEL,fg=INK))
        row.bind('<Return>',lambda e:e.widget.invoke())
        row.bind('<Down>',lambda e,i=len(rows):rows[(i+1)%len(rows)].focus_set())
        row.bind('<Up>',lambda e,i=len(rows):rows[i-1].focus_set())
        rows.append(row)
    # Keep long Steam names from widening the menu beyond the builder.
    panel.update_idletasks()
    width=max(u(285),min(u(475),panel.winfo_reqwidth()))
    panel.place_configure(width=width)
    caption='DECLINE' if receiving else 'CANCEL'
    cancel=ImageTk.PhotoImage(editor.skin.face(caption,ACTION,u(16),GOLD,u(120)),master=panel)
    border=tk.Frame(panel,bg='#80603c',padx=u(1),pady=u(1))
    border.pack(anchor='e',pady=(u(10),0))
    tk.Button(border,image=cancel,bg=BG,activebackground=PANEL,relief='flat',bd=0,
              cursor='hand2',command=lambda:finish(None)).pack(ipadx=u(14),ipady=u(6))
    previous=editor.grab_current()
    panel.grab_set()
    rows[0].focus_set()
    try:
        editor.wait_window(panel)
    finally:
        editor.share_panel=None
        if editor.winfo_exists():
            if previous and previous.winfo_exists():
                previous.grab_set()
            editor.area.focus_set()
    if accepted is None or not editor.winfo_exists():
        return None
    if (app.net is not session or not session.connected or
            recipients(app).get(accepted)!=choices[accepted]):
        raise ValueError('Player disconnected or changed. Select the recipient again.')
    return True if receiving else accepted
