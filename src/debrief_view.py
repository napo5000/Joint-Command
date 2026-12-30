"""Personal battle report and explicit ownership decisions for new units."""
import tkinter as tk

from army_builder import label
from app_version import APP_TITLE
from conquest import refs
from conquest_menu import BG, PANEL, DIM, INK, ACCENT, RULE
from debrief import review_groups
from peer_card import resource_icon
from capacity import display_points
from peer_profile import display_name


def unit_name(app,key):
    if app.resources:
        names=app.resources.names()
        return names.get(key) or names.get(key.lower()) or label(key)
    return label(key)


def panel(app,parent,report):
    box=app.frame(parent,PANEL,pad=12,fill='x',pady=app.u(10))
    box.configure(highlightbackground=RULE,highlightthickness=1)
    app.label(box,f'BATTLE {report.number}',17,ACCENT,True)
    summary=app.frame(box,fill='x')
    summary.columnconfigure(1,weight=1)
    def section(row,title):
        heading=tk.Label(summary,text=title,font=app.font(15,True),fg=INK,bg=PANEL,padx=0,pady=0)
        heading.grid(row=row,column=0,sticky='nw',padx=(0,app.u(17)),pady=app.u(7) if not row else 0)
        content=tk.Frame(summary,bg=PANEL)
        content.grid(row=row,column=1,sticky='ew',pady=app.u(7) if not row else 0)
        return content
    resources=section(0,'Your gains')
    for i,key in enumerate(report.gains):
        resources.columnconfigure(i%4,weight=1,uniform='balance')
        cell=tk.Frame(resources,bg=PANEL)
        cell.grid(row=i//4,column=i%4,sticky='ew')
        resource_icon(app,cell,key)
        app.label(cell,key.upper(),13,DIM,side='left')
        value=display_points(report.gains[key])
        amount=value if value=='0' or value.startswith('-') else '+'+value
        app.label(cell,' '+amount,16,'#98ce9d' if amount.startswith('+') else INK,True,'left')
    items=section(1,'Captured')
    if report.captures:
        from ally_roster import CaptureList
        CaptureList(items,app,report.captures).pack(fill='x')
    else:
        app.label(items,'None',14,DIM)


def choose(app,army,resolved):
    """Keep a linked group together. Closing the dialog defers the entire return."""
    groups=review_groups(army,resolved)
    if not groups:
        return []
    win=tk.Toplevel(app,bg=BG)
    win.title(f'{APP_TITLE}   ·   Assign units')
    win.transient(app)
    win.resizable(False,False)
    from game_backdrop import decorate
    if app.art_root:
        decorate(win,app.art_root,'assign')
    body=app.frame(win,pad=20,fill='both',expand=True,padx=app.u(20),pady=app.u(24))
    header=app.frame(body,fill='x')
    app.label(header,'ASSIGN UNITS',22,ACCENT,True,'left')
    progress=app.label(header,'',15,DIM,side='right')
    box=app.frame(body,PANEL,pad=14,fill='x',pady=app.u(12))
    box.configure(highlightbackground=RULE,highlightthickness=1)
    title=app.label(box,'',18,INK,True,wrap=420)
    detail=app.label(box,'',14,DIM,wrap=420,pady=(app.u(6),0))
    app.label(body,'Who keeps this group? Linked crew stay with their equipment.',14,DIM,wrap=440)
    actions=app.frame(body,fill='x',pady=(app.u(16),0))
    selected=[]
    completed=False
    def show():
        i=len(selected)
        group=[army.rows[j] for j in groups[i]]
        progress.configure(text=f'{i+1} / {len(groups)}')
        names=[unit_name(app,row[0]) for row in group]
        title.configure(text='  +  '.join(names[:4])+(f' + {len(names)-4} more' if len(names)>4 else ''))
        count=sum(len(refs(ids)) for _,_,ids in group)
        location=', '.join(sorted({f'Stage {s}' if s else 'Reserve' for _,s,_ in group}))
        detail.configure(text=f'{location}   ·   {count} unit'+('s' if count!=1 else ''))
        back.configure(state='normal' if selected else 'disabled')
    def assign(owner):
        nonlocal completed
        selected.append(owner)
        if len(selected)==len(groups):
            completed=True
            win.destroy()
        else:
            show()
    def previous():
        if selected:
            selected.pop()
            show()
    app.button(actions,'You',lambda:assign(0))
    ally=display_name(app.ally_name)
    if getattr(app,'party_size',2)>2:
        for i,seat in enumerate(app.party_members()[1:],1):
            row=app.frame(body,fill='x')
            app.button(row,f"P{i+1}  {seat['name'][:24]}",lambda j=i:assign(j))
    else:
        app.button(actions,ally if ally and len(ally)<=14 and ally.casefold()!='you' else 'Ally',lambda:assign(1))
    app.button(actions,'Later',win.destroy,side='right')
    back=app.button(actions,'Back',previous,side='right')
    win.bind('<Escape>',lambda _:win.destroy())
    show()
    win.update_idletasks()
    x=app.winfo_rootx()+(app.winfo_width()-win.winfo_reqwidth())//2
    y=app.winfo_rooty()+(app.winfo_height()-win.winfo_reqheight())//2
    win.geometry(f'+{max(0,x)}+{max(0,y)}')
    win.grab_set()
    app.wait_window(win)
    if completed:
        choices={i:owner for rows,owner in zip(groups,selected) for i in rows}
        return [choices[i] for i,owner in enumerate(resolved) if owner is None]
