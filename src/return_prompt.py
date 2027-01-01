"""One non-modal reminder when the player's post-battle army is ready."""
import tkinter as tk

from app_version import APP_TITLE
from command_badge import heading
from conquest_menu import ACCENT, BG, RULE
from goh_window import game, present_results


def dismiss(app):
    win=app.__dict__.pop('_return_prompt',None)
    if win is not None:
        win.destroy()


def show(app):
    existing=app.__dict__.get('_return_prompt')
    if existing is not None:
        return existing

    # A transient follows its parent into the taskbar while the player is in GOH.
    win=tk.Toplevel(app,bg=BG)
    win.withdraw()
    app._return_prompt=win

    def destroyed(event):
        if event.widget is win and app.__dict__.get('_return_prompt') is win:
            del app._return_prompt

    def open_command():
        dismiss(app)
        app.focus_results()

    win.bind('<Destroy>',destroyed)
    win.protocol('WM_DELETE_WINDOW',win.destroy)
    win.bind('<Escape>',lambda _:win.destroy())
    win.title(APP_TITLE)
    win.resizable(False,False)
    body=app.frame(win,pad=20,fill='both',expand=True)
    heading(app,app.label(body,'BATTLE COMPLETE',24,ACCENT,True))
    tk.Frame(body,bg=RULE,height=1).pack(fill='x',pady=app.u(12))
    message=('Your rewards are saved. Reconnect in Joint Command to return the other armies.'
             if getattr(app,'waiting',None) else 'Open Joint Command to edit your army and keep playing.')
    app.label(body,message,16,wrap=355)
    actions=app.frame(body,fill='x',pady=(app.u(18),0))
    primary=app.button(actions,'Open Joint Command',open_command,True,'right')
    app.button(actions,'Later',win.destroy,side='right')
    win.update_idletasks()

    target=game()
    if target:
        x,y,width,height=target[2:]
    else:
        x,y,width,height=0,0,win.winfo_screenwidth(),win.winfo_screenheight()
    win.geometry(f'+{x+(width-win.winfo_reqwidth())//2}+{y+(height-win.winfo_reqheight())//2}')
    if target:
        win.attributes('-topmost',True)
    try:
        present_results(win)
        primary.focus_set()
    finally:
        if target:
            win.attributes('-topmost',False)
    return win
