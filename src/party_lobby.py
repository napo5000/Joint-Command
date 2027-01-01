"""Joint Command lobby for one host and two or three allies."""
import tkinter as tk
from tkinter.font import Font

import conquest_menu
import debrief_view
import peer_card
from conquest_menu import ACCENT, DIM, GOLD, INK, RULE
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
        self.pack(fill='x',pady=app.u(10))
        for column in range(2):
            self.columnconfigure(column,weight=1,uniform='player')
        self.snapshot=None

    def refresh(self):
        app=self.app
        members=app.party_members()
        preview=bool(app.rules and app.snapshot and not (app.waiting or app.returned or app.recovery))
        self.members=members
        # Updating a balance should leave every
        # player's scroll position and decoded unit portraits intact.
        profiles=[self.portrait(i,m) for i,m in enumerate(members)]
        snapshot=(preview,peer_card.resource_keys(app.rules),tuple((m.get('name'),m['connected']) for m in members),profiles)
        if self.snapshot!=snapshot:
            self.snapshot=snapshot
            for widget in self.winfo_children():
                widget.destroy()
            self.rows=[]
            app.card_states=[]
            app.card_values={}
            app.roster_views=()
            for i,m in enumerate(members):
                mine=i==app.seat
                occupied=mine or m['connected']
                def army(seat=i):
                    player=self.members[seat]
                    return player.get('army'),player.get('stages'),player.get('unlocked') or ()
                card=peer_card.player_card(
                    app,self,i,_name(app,i,m),profiles[i],mine,i==0,
                    m.get('army') if occupied else None,m['status'] if occupied else 'Waiting to join',
                    m.get('balances') if occupied else None,preview and occupied,preview=army)
                self.rows.append(card)
        for i,(m,card) in enumerate(zip(members,self.rows)):
            if not m['connected'] and i!=app.seat:
                continue
            state=app.card_states[i]
            status=m['status']
            army=m.get('army')
            if i==app.seat and not app.local:
                army=app.factions.get(app.faction.get(),army)
            if state.army!=army:
                state.configure(image='',text='')
                state.army=army
                conquest_menu.faction_flag(app,state,army)
            prefix='  ' if state['image'] else (army.upper()+' · ' if army else '')
            state.configure(text=prefix+status,fg='#98ce9d' if status=='Ready' else DIM)
            values=m.get('balances')
            for key in peer_card.resource_keys(app.rules):
                app.card_values[i,key].configure(text=' '+(display_points(values[key]) if values and key in values else '…'))
        for view in app.roster_views:
            view.refresh()

    def portrait(self,i,member):
        app=self.app
        if i==app.seat:
            return peer_card.local_portrait(app)[1]
        if not member['connected']:
            return None
        if app.role=='host':
            profile=app.net.seats[i].link.peer_profile
        else:
            profile=app.net.peer_profile if i==0 else None
        return profile[1] if profile else None


def refresh(app):
    seats=getattr(app,'party_seats',None)
    if seats and seats.winfo_exists():
        seats.refresh()


def scrollbar(app):
    # Leave both columns at their two-player width. A short window can
    # scroll the whole lobby as well as individual multi-stage rosters.
    canvas=app.canvas
    from tkinter import ttk
    style=ttk.Style(canvas)
    style.configure('Lobby.Vertical.TScrollbar',troughcolor=canvas['bg'],background=RULE,
                    bordercolor=canvas['bg'],lightcolor=RULE,darkcolor=RULE,arrowcolor=INK)
    bar=ttk.Scrollbar(canvas,orient='vertical',command=canvas.yview,style='Lobby.Vertical.TScrollbar')
    def scrolled(first,last):
        bar.set(first,last)
        if float(first)>0 or float(last)<1:
            bar.place(relx=1,anchor='ne',width=app.u(9),relheight=1)
        else:
            bar.place_forget()
    canvas.configure(yscrollcommand=scrolled)


def draw(app,root):
    scrollbar(app)
    if app.report and app.net.connected:
        debrief_view.panel(app,root,app.report)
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
    warning=app.error or app.transfer.warning or getattr(app,'mod_warning','')
    if warning:
        app.label(root,warning,15,GOLD,True,wrap=580,pady=app.u(5))
    app.party_seats=Seats(app,root)
    app.party_seats.refresh()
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
