"""One lobby invitation with an independent connection per guest."""
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import hashlib
import json
import os
from queue import Empty, Full
import re
import tempfile
import uuid

import ally_roster
import peer_card
import squad_share
from conquest import check, Save
from delivery import result_id
from peer_profile import display_name
from session import Session, receive, result, unpack
from slots import active, atomic_json, fingerprint


@dataclass
class Seat:
    link: Session
    joined: bool=False
    roster: Save=None
    revision: str=None
    accepted: bool=False
    name: str=''
    persona: str=''
    status: str='Connected'
    balances: dict=None
    stages: tuple=()
    unlocked: tuple=()
    army: str=''
    preview_snapshot: str=None
    receipt: str=None
    pending: deque=field(default_factory=deque)

    def enqueue(self,msg):
        # Control packets stay ordered behind in-flight traffic. A full
        # transport for one guest must never interrupt a party broadcast.
        if not self.pending:
            try:
                self.link.out.put_nowait(msg)
                return
            except Full:
                pass
        if msg['kind'] in ('ready','cancelled','synced','result','army','sync_error'):
            if msg['kind']=='result' and any(m.get('result_id')==msg['result_id']
                                             and m['kind']=='result' for m in self.pending):
                return
            self.pending.append(msg)
        elif msg['kind'] not in ('balances','board'):
            raise ValueError('Player connection is busy. Try again.')

    def flush(self):
        while self.pending and self.joined and self.link.connected:
            try:
                self.link.out.put_nowait(self.pending[0])
            except Full:
                return
            self.pending.popleft()

    def withdraw(self):
        self.roster=self.revision=None
        self.accepted=False
        self.status='Connected'


class Party:
    """The listener assigns connections. The manager owns each player's lobby state."""
    peer_profile=peer_faction=None
    peer_steam_id=0
    can_share=True

    def __init__(self,count,allocation,ip=None):
        self.seats={i:Seat(Session()) for i in range(1,count)}
        self.allocation=allocation
        self.identities=json.loads(allocation.read_text('utf8')) if allocation.exists() else {}
        check(isinstance(self.identities,dict) and set(self.identities)<={str(i) for i in self.seats}
              and all(isinstance(v,str) and re.fullmatch('[0-9a-f]{32}',v) for v in self.identities.values())
              and len(set(self.identities.values()))==len(self.identities),
              'Invalid campaign seats. Restore the party file from backup.')
        self.listener=Session()
        self.listener.route=self.route
        self.events=self.out=self
        self.last_board=None
        try:
            self.code=self.listener.host(ip) if ip else self.listener.internet()
        except Exception:
            self.close()
            raise

    def close(self):
        self.listener.close()
        for seat in self.seats.values():
            seat.link.close()

    @property
    def connected(self):
        return any(s.joined and s.link.connected for s in self.seats.values())

    @property
    def all_connected(self):
        return all(s.joined and s.link.connected for s in self.seats.values())

    @property
    def complete(self):
        return self.all_connected and all(s.roster for s in self.seats.values())

    def empty(self):
        return self.listener.events.empty() and all(s.link.events.empty() for s in self.seats.values())

    def get_nowait(self):
        if not self.listener.events.empty():
            return self.listener.events.get_nowait()
        for i,s in self.seats.items():
            try:
                return dict(s.link.events.get_nowait(),_seat=i)
            except Empty:
                continue
        raise Empty

    def flush(self):
        for s in self.seats.values():
            s.flush()

    def full(self):
        # Keep the last two transport slots available for control messages.
        return any(s.pending or s.link.out.qsize()>=s.link.out.maxsize-2
                   for s in self.seats.values() if s.joined)

    def send(self,i,msg):
        s=self.seats[i]
        check(s.link.connected and s.joined,f'Player {i+1} disconnected. Reconnect with the same code.')
        s.enqueue(msg)

    def put_nowait(self,msg):
        if msg['kind'] in ('share_squad','share_reply'):
            self.send(msg['target'],dict(msg,sender=0))
            return
        check(msg['kind'] in ('cancelled','balances','sync_error','ready'),'Expected an individual recipient.')
        for s in self.seats.values():
            if s.joined and s.link.connected:
                data=dict(msg,revision=s.revision) if msg['kind']=='ready' else msg
                s.enqueue(data)
            if msg['kind']=='cancelled':
                s.withdraw()

    def route(self,sock):
        # The single accepting thread owns the persisted mapping. Never give
        # a returning player's seat to a different profile while they're away.
        sock.sendall(bytes.fromhex(self.allocation.stem))
        identity=receive(sock,16).hex()
        if self.listener.done.is_set():
            return
        key=next((k for k,v in self.identities.items() if v==identity),None)
        new_player=key is None
        if new_player:
            key=next((str(i) for i in self.seats if str(i) not in self.identities),None)
            if key is None:
                sock.sendall(b'FL')
                return
        link=self.seats[int(key)].link
        if link.worker and link.worker.is_alive():
            sock.sendall(b'IN')
            return
        sock.sendall(b'OK')
        profile=link.handshake(sock)
        if profile is None:
            return
        if new_player:
            updated={**self.identities,key:identity}
            atomic_json(self.allocation,updated)
            self.identities=updated
        return link,profile


def check_size(meta,count):
    check(meta.get('commanders',2)==count and len(meta['players'])==count,
          'Campaign size mismatch. Reopen the original campaign with Continue.')


def start(app,out,ip=None):
    key=hashlib.sha256(repr((app.profile.get(),app.local.path.name,app.party_key)).encode()).hexdigest()
    app.net.close()
    app.net=Party(app.party_size,out/'Parties'/(key+'.json'),ip)
    app.invite=app.net.code


def guest_identity(folder,campaign):
    check(isinstance(campaign,str) and re.fullmatch('[0-9a-f]{64}',campaign),'Missing party identity.')
    path=folder/(campaign+'.json')
    if not path.exists():
        # Multiple instances with the same local profile must agree on their
        # first identity, even if both attempt to join at once.
        folder.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            new=Path(tmp)/path.name
            atomic_json(new,uuid.uuid4().hex)
            try:
                os.link(new,path)
            except FileExistsError:
                pass
    identity=json.loads(path.read_text('utf8'))
    check(isinstance(identity,str) and re.fullmatch('[0-9a-f]{32}',identity),
          'Invalid profile identity. Restore your Joint Command identity from backup.')
    return identity


def identify_guest(app,msg,out):
    n,i=msg.get('count'),msg.get('seat')
    check(app.role=='guest' and not app.other and not app.round_id and type(n)==type(i)==int
          and n in (3,4) and 0<i<n,'Invalid seat assignment.')
    app.party_size,app.seat=n,i
    if not app.net.shared:  # Compatibility with existing per-seat JC3 invitations.
        identity=guest_identity(out/'Identities'/app.profile.get(),msg.get('campaign'))
        app.net.out.put_nowait(dict(kind='seat_id',identity=identity))


def member(name,status,army,balances,stages,unlocked,connected):
    return dict(name=display_name(name),status=status,army=army,balances=balances,
                stages=stages or (),unlocked=unlocked or (),connected=connected)


def members(app):
    staged,unlocks=ally_roster.local_preview(app)
    me=member(app.party_name,peer_card.status(app),app.local.info['army'] if app.local else '',
              app.balances,staged,unlocks,True)
    if app.role=='guest':
        rows=list(app.board) if len(app.board)==app.party_size else [
            member(f'Player {i+1}','Waiting','',None,(),(),False) for i in range(app.party_size)]
        rows[app.seat]=me
        return rows
    rows=[me]
    for i,s in app.net.seats.items():
        online=s.joined and s.link.connected
        name=(s.link.peer_profile or ('',))[0] or s.name or f'Player {i+1}'
        status='Waiting' if not online else 'Ready' if s.roster else s.status
        rows.append(member(name,status,s.link.peer_faction or s.army,s.balances,s.stages,s.unlocked,online))
    return rows


def update_board(app):
    rows=members(app)
    if rows!=app.net.last_board and not app.net.full():
        for i,s in app.net.seats.items():
            if s.joined and s.link.connected:
                app.net.send(i,dict(kind='board',rows=rows,snapshot=app.snapshot))
        app.net.last_board=rows
        peer_card.refresh(app)


def read_board(app,msg):
    if msg.get('snapshot')!=app.snapshot or len(msg.get('rows',()))!=app.party_size:
        return
    rows=[]
    for row in msg['rows']:
        rows.append(member(str(row['name'])[:64],str(row['status'])[:32],str(row['army'])[:24],
            peer_card.amounts(row['balances'],app.rules),ally_roster.decode(row['stages']),
            ally_roster.decode_unlocks(row['unlocked']),row['connected'] is True))
    app.board=rows
    peer_card.refresh(app)


def read_returns(record,count,paths=None):
    # The split produces all guest saves together. Verify the same set on
    # every offer, retry and acknowledgement, including after a restart.
    check_size(json.loads(record.with_name('commanders.json').read_text('utf8')),count)
    manifest=json.loads(record.with_name('returns.json').read_text('utf8'))
    first=Path(record.read_text('utf8')).resolve()
    folder=first.parent
    check(folder.parent==record.parent.parent.resolve() and len(manifest)==count-1
          and re.fullmatch(r'Round \d+ [0-9a-f]{8}',folder.name)
          and (paths is None or len(paths)==len(manifest)), 'Invalid player result manifest.')
    saves=[]
    for i,row in enumerate(manifest,2):
        name=f'P{i} {folder.name}'
        path=folder/(name.lower()+'.sav')
        check(Path(row['path']).resolve()==path and path.resolve()==path
              and (i!=2 or first==path) and (paths is None or Path(paths[i-2]).resolve()==path),
              'Unexpected player result path. Restore the session backups.')
        save=Save(path)
        check(save.digest==row['digest']==fingerprint(path) and save.info['name'].strip('"')==name,
              'Player result changed. Restore the session backups.')
        saves.append(save)
    return saves


def send_campaign(app,packet,meta,only=None):
    net=app.net
    results=read_returns(app.record,app.party_size,app.result_paths) if app.waiting else None
    net.last_board=None
    for i,s in net.seats.items():
        if only and only!=i:
            continue
        s.withdraw()
        s.receipt=None
        # A returning player can reconnect after their result was acknowledged.
        # Keep their preview only for the exact same campaign revision.
        if meta or s.preview_snapshot!=packet['snapshot']:
            s.balances=None
            s.stages=s.unlocked=()
        s.preview_snapshot=packet['snapshot']
        if not s.joined or not s.link.connected:
            continue
        data=dict(packet,seat=i,commanders=app.party_size,protocol=3)
        if meta:
            data['revision']=meta['revisions'][i-1]
            if app.waiting:
                s.receipt=data['result_id']=result_id(results[i-1])
        net.send(i,data)


def sync_ready(app):
    # The existing host flow may proceed only with the entire party.
    app.other=app.net.seats[1].roster if app.net.complete else None
    app.revision=app.net.seats[1].revision if app.other else None
    app.ally_name=', '.join(r['name'] for r in members(app)[1:] if r['connected'])


def cancel(app,reason):
    token,app.preparing=app.preparing,None
    app.other=app.revision=None
    app.net.put_nowait(dict(kind='cancelled',token=token,reason=reason))


def prepare(app,token):
    check(app.net.complete,'Wait for every player to select Ready.')
    from capacity import validate_party
    validate_party(app.local,[s.roster for s in app.net.seats.values()],app.validation_rules())
    check(not app.net.full(),'Waiting for a connection. Try again.')
    try:
        for i,s in app.net.seats.items():
            s.accepted=False
            app.net.send(i,dict(kind='prepare',token=token,snapshot=app.snapshot,revision=s.revision,**app.host_preview()))
    except Exception:
        app.preparing=token
        cancel(app,'prepare')
        raise


def merge(app,out):
    from conquest import join_party
    check(app.net.complete and all(s.accepted for s in app.net.seats.values()),'Every player must confirm the merge.')
    guests=[s.roster for s in app.net.seats.values()]
    revisions=[s.revision for s in app.net.seats.values()]
    path=join_party(app.local,guests,out,rules=app.validation_rules(),revisions=revisions,
                    grant=app.grant,native=True,orders='')
    return path


def send_returns(app,only=None):
    results=read_returns(app.record,app.party_size,app.result_paths)
    for i,s in app.net.seats.items():
        if (only and i!=only) or not (s.joined and s.link.connected and s.roster):
            continue
        if app.record.with_name(f'delivered-{i}').exists():
            continue
        save=results[i-1]
        receipt=result_id(save)
        check(s.receipt in (None,receipt),'The pending result changed. Check the session backups.')
        s.receipt=receipt
        app.net.send(i,dict(result(save),battle=app.record.parent.name,result_id=s.receipt,revision=s.revision))
    app.ready='Returning armies'
    app.note='Keep the session open until everyone receives their result.'
    app.render()


def received(app,i,m):
    if not app.waiting or m.get('battle')!=app.record.parent.name:
        return
    expected=app.net.seats[i].receipt
    if not expected or m.get('result_id')!=expected:
        return
    results=read_returns(app.record,len(app.net.seats)+1,app.result_paths)
    check(result_id(results[i-1])==expected,'The pending result changed. Check the session backups.')
    app.record.with_name(f'delivered-{i}').touch()
    if all(app.record.with_name(f'delivered-{j}').exists() for j in app.net.seats):
        app.record.with_name('delivered').touch()
        app.waiting=app.return_id=app.other=None
        app.ready=''
        app.confirm_sync('All armies saved')
        app.watch_key=app.sync_due=app.snapshot=None
        app.next_scan=0
        for s in app.net.seats.values():
            s.withdraw()
            s.receipt=None
        app.note='All armies returned.'
        # Publish to every connected seat before a late rejoin can advance
        # snapshot for just one player and skip the others' next round.
        if app.net.connected:
            app.publish()
            # publish() invalidates the previous board. Seed the new one
            # from the verified returns until the next live planner update.
            for seat,s in app.net.seats.items():
                saved=results[seat-1]
                s.stages=ally_roster.deployment(saved)
                s.unlocked=ally_roster.unlocked(saved)
                s.balances=peer_card.amounts(saved.info,app.rules)
                s.army=saved.info['army']
    app.render()


def host_event(app,m,out,compatible,army_id):
    net=app.net
    k=m['kind']
    if k=='relay_error':
        app.error='Lobby relay unavailable. Retrying… '+m['reason']
        app.render()
        return
    i=m['_seat']
    s=net.seats[i]
    if k=='version_mismatch':
        app.error=f"Player {i+1} - {m['reason']}"
        app.render()
        return
    if k=='lost':
        was_joined=s.joined
        s.pending.clear()
        s.joined=False
        s.withdraw()
        if not was_joined:
            return
        sync_ready(app)
        if app.preparing:
            cancel(app,'prepare')
        if app.round_id and not app.returning_only():
            app.transfer.stop('A player disconnected. Assign remaining units manually in GOH.')
        app.error=f'Player {i+1} disconnected. Rejoin using the same code.'
    elif k=='connected' and not s.joined:
        if not s.link.connected:
            return
        s.joined=True
        s.link.out.put_nowait(dict(kind='seat',count=app.party_size,seat=i))
        app.error=''
        app.resume_return()
        state=app.record.with_name('commanders.json') if app.waiting else active(app.local,out)
        if state:
            meta=json.loads(state.read_text('utf8'))
            original=Save(state.parent/'backups'/(meta['original']+'.sav'))
            app.send_campaign(original,state,only=i)
        else:
            check(fingerprint(app.local.path)==app.local.digest,'Wait for the host campaign to finish saving.')
            app.send_campaign(app.local,only=i)
        sync_ready(app)
    elif not s.joined:
        return
    elif k=='balances':
        if m.get('snapshot')!=app.snapshot:
            return
        s.balances=peer_card.amounts(m.get('values'),app.rules)
        s.stages=ally_roster.decode(m.get('stages')) or ()
        s.unlocked=ally_roster.decode_unlocks(m.get('unlocked'))
        if m.get('status') in ('Building army','Connected','Choosing faction','Check GoH mods'):
            s.status=m['status']
        return
    elif k in ('share_squad','share_reply'):
        dest=m.get('target')
        check(type(dest)==int and 0<=dest<app.party_size and dest!=i,'Invalid transfer recipient.')
        m=dict(m,sender=i)
        if dest:
            net.send(dest,m)
        else:
            squad_share.event(app,m,out)
        return
    elif k=='army':
        if m.get('based_on')!=app.snapshot or app.preparing or s.roster:
            return
        check(m.get('protocol')==3 and m.get('seat')==i and m.get('player_ready') is True
              and isinstance(m.get('revision'),str) and m['revision'],'Unexpected player or client version.')
        ally=unpack(m)
        check(m.get('rules_id')==app.rules_id and ally.info['army'] in app.rules['factions'],
              'Client army does not match the host catalog.')
        state=app.record.with_name('commanders.json') if app.waiting else active(app.local,out)
        if state:
            meta=json.loads(state.read_text('utf8'))
            check(meta['revisions'][i-1]==m['revision'] and meta['army_ids'][i-1]==army_id(ally),
                  f'Reconnect the original player {i+1} with the same army.')
        else:
            issue=compatible(app.local,ally,allow_empty_host=True)
            check(not issue,issue)
        # Native Steam and GOH lookups require byte-exact names, including
        # repeated spaces and emoji joiners. Never render the raw persona.
        raw=m.get('display')
        s.name=display_name(raw)
        s.persona=raw if (s.name and len(raw)<=64
                          and not re.search(r'[\x00-\x1f\x7f-\x9f\ud800-\udfff]',raw)
                          and len(raw.encode('utf8'))<256) else ''
        s.roster=ally
        s.revision=m['revision']
        s.balances=peer_card.amounts(ally.info,app.rules)
        s.stages=ally_roster.deployment(ally)
        s.unlocked=ally_roster.unlocked(ally)
        s.army=ally.info['army']
        sync_ready(app)
        net.send(i,dict(kind='synced',snapshot=app.snapshot,revision=s.revision))
        app.confirm_sync(f'Player {i+1} ready')
        if app.waiting:
            send_returns(app,i)
        elif state and net.complete:
            pending=app.reload_pending
            if pending and pending[0]==state:
                # Retain the original token and log checkpoint for guests
                # who stayed connected, even if GOH loaded while we waited.
                app.check_reload()
            elif app.find_result(state):
                app.changed_during_reload(state,None)
            elif app.prepared_army and app.round_id==state.parent.name:
                app.check_prepared(state)
                if app.prepared_army:
                    app.confirm_round(state,None,meta)
            else:
                app.await_reload(state)
    elif k=='editing' and not (app.round_id or app.waiting or app.returned):
        if m.get('based_on')!=app.snapshot:
            return
        if app.preparing:
            cancel(app,'prepare')
        s.withdraw()
        s.status='Building army'
        sync_ready(app)
    elif k in ('accepted','declined'):
        if not app.preparing or m.get('token')!=app.preparing:
            return
        if k=='declined' or not net.complete or m.get('revision')!=s.revision:
            cancel(app,'prepare')
            app.error='A roster changed. Select Ready again.'
        else:
            s.accepted=True
            if all(peer.accepted for peer in net.seats.values()):
                try:
                    app.commit_pair()
                except Exception:
                    if not app.round_id:
                        cancel(app,'prepare')
                    raise
    elif k=='received':
        received(app,i,m)
        return
    elif k=='sync_error':
        app.error=f"Player {i+1}: {str(m.get('reason','Sync failed'))[:160]}"
    else:
        return
    app.render()
