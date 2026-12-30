"""Inline squad transfer prompt inside the existing army editor."""
import tkinter as tk
from PIL import Image, ImageTk

from conquest_menu import ACCENT, BG, EDGE, INK, PANEL, RULE
from goh_ui import ACTION, GOLD, ui_sound
from peer_profile import SIZE, display_name


def confirm(editor, names, receiving=False):
    app=editor.owner
    profile=app.net.peer_profile
    name,pixels=profile or ('',None)
    name=name or display_name(app.ally_name) or 'Ally'
    if editor.share_panel is not None:
        return False

    if getattr(app,'party_size',2)>2:
        seat=editor.share_peer
        name=f"P{seat+1}  {app.party_members()[seat]['name']}"
        pixels=None
    scale=min(app.scale,editor.area.winfo_width()/600,editor.area.winfo_height()/380)
    def u(n):
        return max(1,round(n*scale))
    panel=tk.Frame(editor.area,bg=BG,highlightbackground=EDGE,highlightthickness=u(2),
                   padx=u(16),pady=u(14))
    editor.share_panel=panel
    panel.place(relx=.5,rely=.5,anchor='center')
    accepted=False
    def finish(ok):
        nonlocal accepted
        accepted=ok
        panel.destroy()
        ui_sound(editor.files.layers[0])

    question=('Accept ' if receiving else 'Confirm send ')+names
    # Use the same typeface and action border as the builder toolbar.
    title=ImageTk.PhotoImage(editor.skin.face(question.upper(),ACTION,u(21),INK,u(470)),master=panel)
    tk.Label(panel,image=title,bg=BG,anchor='w').pack(fill='x')
    tk.Frame(panel,height=u(1),bg=EDGE).pack(fill='x',pady=u(10))
    size=u(48)
    if pixels:
        avatar=Image.frombytes('RGB',(SIZE,SIZE),pixels).resize((size,size),Image.Resampling.LANCZOS)
    else:
        from PIL import ImageDraw, ImageFont
        avatar=Image.new('RGB',(size,size),EDGE)
        ImageDraw.Draw(avatar).text((size//2,size//2),name[0].upper(),fill=ACCENT,
                                    font=ImageFont.load_default(size=u(25)),anchor='mm')
    photo=ImageTk.PhotoImage(avatar,master=panel)
    row=tk.Button(panel,text='  '+name,image=photo,compound='left',anchor='w',justify='left',
                  font=('Bahnschrift',-u(19)),fg=INK,bg=PANEL,relief='flat',bd=0,
                  activebackground=EDGE,activeforeground=INK,padx=u(9),pady=u(8),
                  cursor='hand2',wraplength=u(330),command=lambda:finish(True))
    row.pack(fill='x',ipadx=u(4))
    row.bind('<Enter>',lambda e:row.configure(bg=RULE,fg=ACCENT))
    row.bind('<Leave>',lambda e:row.configure(bg=PANEL,fg=INK))
    row.bind('<Return>',lambda e:row.invoke())
    caption='DECLINE' if receiving else 'CANCEL'
    cancel=ImageTk.PhotoImage(editor.skin.face(caption,ACTION,u(16),GOLD,u(120)),master=panel)
    border=tk.Frame(panel,bg='#80603c',padx=u(1),pady=u(1))
    border.pack(anchor='e',pady=(u(10),0))
    tk.Button(border,image=cancel,bg=BG,activebackground=PANEL,relief='flat',bd=0,
              cursor='hand2',command=lambda:finish(False)).pack(ipadx=u(14),ipady=u(6))
    previous=editor.grab_current()
    panel.grab_set()
    row.focus_set()
    try:
        editor.wait_window(panel)
    finally:
        editor.share_panel=None
        if editor.winfo_exists():
            if previous and previous.winfo_exists():
                previous.grab_set()
            editor.area.focus_set()
    return accepted and editor.winfo_exists() and app.net.peer_profile==profile
