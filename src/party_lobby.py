"""Joint Command lobby for one host and two or three allies."""
import tkinter as tk
from tkinter.font import Font

import ally_roster
import conquest_menu
import debrief_view
import peer_card
from conquest_menu import ACCENT, DIM, EDGE, GOLD, INK, PANEL
from peer_profile import display_name
from capacity import display_points


def _title(app,parent,text,width):
    font=Font(root=parent,font=app.font(16,True))
    if font.measure(text)>app.u(width):
        while text and font.measure(text+'…')>app.u(width):
            text=text[:-1]
        text+='…'
    return app.label(parent,text,16,INK,True,'left',wrap=0)


def _name(app,i,member):
    name=display_name(member.get('name'))
    return name or ('You' if i==app.seat else 'Host' if not i else 'Player '+str(i+1))


class Seats(tk.Frame):
    def __init__(self,app,root):
        super().__init__(root,bg=root['bg'])
        self.app=app
        self.pack(fill='x')
        self.snapshot=None

    def select(self,i):
        self.app.share_target=i
        self.refresh()

    def refresh(self):
        app=self.app
        members=app.party_members()
        others=[i for i,m in enumerate(members) if i!=app.seat and m['connected']]
        if app.share_target not in others and not app.planner:
            app.share_target=next(iter(others),None)
        target=app.share_target if app.share_target in others else None
        preview=bool(app.rules and app.snapshot and target is not None and
                     not (app.waiting or app.returned or app.round_id or app.recovery))
        # Keep scroll positions and decoded portraits while balances change.
        self.members=members
        snapshot=(target,preview,tuple((m.get('name'),m['connected']) for m in members))
        if self.snapshot!=snapshot:
            self.snapshot=snapshot
            for widget in self.winfo_children():
                widget.destroy()
            self.rows=[]
            for i,member in enumerate(members):
                self.rows.append(self.row(i,member,target))
            app.roster_views=()
            if preview:
                self.rosters(target)
        for i,(member,(state,amounts)) in enumerate(zip(members,self.rows)):
            if not member['connected'] and i!=app.seat:
                continue
            status=member['status']
            army=member.get('army')
            if i==app.seat and not app.local:
                army=app.factions.get(app.faction.get(),army)
            if state.army!=army:
                state.configure(image='',text='')
                state.army=army
                conquest_menu.faction_flag(app,state,army)
            prefix='  ' if state['image'] else (army.upper()+' · ' if army else '')
            state.configure(text=prefix+status,fg='#98ce9d' if status=='Ready' else DIM)
            balances=member.get('balances') or {}
            for key,label in amounts.items():
                label.configure(text=display_points(balances.get(key,'—')))
        for view in app.roster_views:
            view.refresh()

    def row(self,i,member,target):
        app=self.app
        mine=i==app.seat
        occupied=mine or member['connected']
        row=app.frame(self,PANEL,fill='x',pad=7,pady=app.u(2))
        row.configure(highlightthickness=1,highlightbackground=ACCENT if i==target else EDGE)
        seat=tk.Label(row,text='P'+str(i+1),font=app.font(18,True),
                      bg='#483220' if occupied else EDGE,fg=ACCENT if occupied else DIM,
                      width=3,pady=app.u(8),bd=0)
        seat.pack(side='left',padx=(0,app.u(9)))
        actions=app.frame(row,side='right')
        actions.configure(width=app.u(128),height=app.u(46))
        actions.pack_propagate(False)
        if occupied and not mine and not (app.preparing or app.round_id or app.waiting or app.returned):
            if i==target:
                app.label(actions,'Selected',14,ACCENT,True,'right',padx=app.u(15))
            else:
                app.button(actions,'Select',lambda:self.select(i),side='right')
        identity=app.frame(row,side='left',fill='y')
        heading=app.frame(identity,fill='x')
        _title(app,heading,_name(app,i,member),149-35*(not i)-31*mine)
        if not i:
            app.label(heading,'HOST',11,ACCENT,True,'left',padx=app.u(3))
        if mine:
            app.label(heading,'YOU',11,DIM,True,'left',padx=app.u(3))
        state=app.label(identity,'' if occupied else 'Waiting to join',13,DIM,wrap=200)
        state.army=None
        amounts={}
        if occupied:
            grid=app.frame(row,side='right')
            for j,key in enumerate(peer_card.KEYS):
                cell=tk.Frame(grid,bg=PANEL)
                cell.grid(row=j//2,column=j%2,sticky='w',padx=app.u(3))
                peer_card.resource_icon(app,cell,key)
                app.label(cell,key.upper(),11,DIM,side='left')
                amounts[key]=app.label(cell,'',14,INK,True,'left',padx=app.u(3))
                amounts[key].configure(width=7,wraplength=0)
        return state,amounts

    def rosters(self,target):
        app=self.app
        pair=app.frame(self,fill='x',pady=(app.u(6),0))
        for column,i in enumerate((app.seat,target)):
            pair.columnconfigure(column,weight=1,uniform='roster')
            card=tk.Frame(pair,bg=PANEL,padx=app.u(9),pady=app.u(6))
            card.grid(row=0,column=column,sticky='nsew',padx=app.u(2))
            heading=app.frame(card,fill='x')
            if column:
                app.label(heading,'Share with P'+str(i+1),14,ACCENT,True,'left',padx=(0,app.u(8)))
                _title(app,heading,_name(app,i,self.members[i]),148)
            else:
                app.label(heading,'Your army',16,INK,True,'left')
            def preview(seat=i):
                m=self.members[seat]
                return m.get('army'),m.get('stages'),m.get('unlocked') or ()
            roster=ally_roster.Roster(card,app,i==app.seat,preview)
            roster.pack(fill='x',pady=(app.u(5),0))
            app.roster_views+=(roster,)


def refresh(app):
    seats=getattr(app,'party_seats',None)
    if seats and seats.winfo_exists():
        seats.refresh()


def draw(app,root):
    app.guest_actions=app.army_message=app.invite_notice=None
    app.card_states=[]
    app.roster_views=()
    app.shown_identity=peer_card.identity(app.net)
    host=app.role=='host'
    campaign=app.local if host else app.other
    heading=app.frame(root,fill='x',pady=(0,app.u(6)))
    if campaign:
        _title(app,heading,campaign.info['name'].strip('"'),405)
    app.label(heading,str(app.party_size)+' players',15,ACCENT,True,'right')
    if host and app.invite:
        invitation=app.frame(root,fill='x',pady=(0,app.u(6)))
        app.button(invitation,'Copy code',app.copy,True,'right')
        app.invite_notice=app.label(invitation,'Send the same code privately to all allies.',
                                    14,DIM,side='left',wrap=436)
    actions=app.frame(root,fill='x')
    app.party_seats=Seats(app,root)
    app.party_seats.refresh()
    if app.error or app.transfer.warning:
        app.label(root,app.error or app.transfer.warning,15,GOLD,True,wrap=580,pady=app.u(5))
    if app.preparing:
        app.lobby_status(actions,'Confirming armies…' if host else 'Waiting for host to load…')
    elif app.returned:
        app.lobby_status(actions,'Battle saved')
        if app.net.connected and not app.detected and not app.reviewing:
            app.button(actions,'Return armies',app.recover,True,'right')
    elif app.waiting:
        app.lobby_status(actions,'Returning armies…')
        if app.net.connected:
            app.button(actions,'Retry return',app.send_return,True,'right')
    elif app.ready or app.round_id or app.recovery:
        app.lobby_status(actions,app.ready or 'Resuming battle…')
        if host and app.round_id:
            if app.reload_pending and not app.transfer.active:
                app.button(actions,'Open GOH',app.launch,True,'right')
            app.button(actions,'Undo',app.undo,side='right')
    elif host:
        if app.net.connected and app.local:
            app.button(actions,'Build Army',app.open_host_planner,True,'right')
            if app.planning_warning:
                app.label(actions,app.planning_warning,14,GOLD,wrap=390)
            elif app.host_confirmed:
                app.lobby_status(actions,'Waiting for all players…' if not app.other else 'Preparing your save…')
        elif not app.invite:
            app.button(actions,'Create invitation',app.host,True,'right')
    elif app.net.connected and app.other:
        app.guest_actions=actions
        app.draw_guest_actions()
    else:
        app.lobby_status(actions,'Receiving campaign…' if app.net.connected else 'Disconnected')
    if app.note and not app.army_message and not app.error and app.note!=app.transfer.warning:
        app.label(root,app.note,14,DIM,wrap=580,pady=app.u(4))
    if app.report and app.net.connected:
        debrief_view.panel(app,root,app.report)
