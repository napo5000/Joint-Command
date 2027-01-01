"""Transfer one campaign row, including its own crew, between planning drafts."""
from hashlib import sha256
import json
from queue import Full
import re
import uuid
from share_panel import confirm

from capacity import shared_unit, unit_cp, within_cp
from conquest import Army, check, refs
from slots import atomic_json,fingerprint


def signature(army):
    return sha256(army.text().encode('latin1')).hexdigest()


def directory(app,out):
    identity=(app.role,app.snapshot,app.rules_id)
    if getattr(app,'party_size',2)>2:
        identity+=(app.seat,)
    key=sha256(repr(identity).encode()).hexdigest()
    return out/'Squad transfers'/key


def message(editor,text):
    editor.notice=text
    editor.refresh()


def resume(app,editor,out):
    if not app.snapshot:
        return
    path=directory(app,out)/'pending.json'
    if path.exists():
        pending=json.loads(path.read_text(encoding='utf8'))
        if signature(editor.model.army)==pending['after']:
            path.unlink()
            return
        editor.model.sharing=True
        message(editor,'Unconfirmed squad delivery. Open both builders and click Retry share.')


def planning(app):
    p=app.planner
    return (p and not p.testing and app.net.connected and app.snapshot and not
            (app.preparing or app.round_id or app.recovery or app.returned or app.waiting)
            and p.rules_id==app.rules_id and app.local and app.local.digest==p.model.local.digest
            and fingerprint(app.local.path)==app.local.digest)


def contents(rules,squad,*,resuming=False):
    """Honor a previously journaled delivery, but never accept a new multi-row share."""
    check(len(squad.rows)==1 or (resuming and len(squad.rows)<=64 and len(squad.groups())==1),
          'Select a single squad or vehicle to share.')
    equipment=squad.equipment()
    specs={}
    cost=0
    for key,stage,ids in squad.rows:
        check(stage==0 and refs(ids),'Only complete reserve groups can be shared.')
        unit=shared_unit(rules,key)
        if unit is None:
            check(equipment and all(key not in f['units'] for f in rules['factions'].values()),
                  'Cannot share this squad with the active mods.')
        else:
            cost+=unit_cp(unit,key)
        specs[key]=unit
    return specs,cost


def shareable(builder,index):
    if type(index) is not int or not 0<=index<len(builder.army.rows):
        return False
    key,stage,ids=builder.army.rows[index]
    return (stage!=6 and 'sp' not in builder.units.get(key,{}) and
            (key in builder.units or bool(refs(ids) & builder.army.equipment())))


def split_share(army,index):
    """Dismount visitors to the selected row without changing the live draft."""
    check(type(index) is int and 0<=index<len(army.rows),'Select a squad or vehicle to share.')
    detached=army.separate(index)
    squad=detached.subset([0 if i==index else None for i in range(len(army.rows))])
    kept=detached.subset([None if i==index else s for i,(_,s,_) in enumerate(army.rows)])
    return squad,kept


def send(app,p,index,out):
    check(planning(app),'Connect both players and open Build Army on both PCs first.')
    check(getattr(app.net,'can_share',False),'Both players need the latest Joint Command.')
    b=p.model
    path=directory(app,out)/'pending.json'
    if not b.sharing:
        check(shareable(b,index),'Cannot share this squad with the active mods.')
        before=signature(b.army)
        squad,kept=split_share(b.army,index)
        specs,_=contents(app.rules,squad)
        names=' + '.join(p.title_for(key) for key in specs)
        selected=confirm(p,names)
        if selected is None or selected is False:
            return
        target=None
        if getattr(app,'party_size',2)>2:
            target=selected
            check(type(target) is int and 0<=target<app.party_size and target!=app.seat
                  and app.party_members()[target]['connected'],'This player disconnected. Select a teammate again.')
        check(planning(app) and app.planner is p and signature(b.army)==before,'Campaign changed. Reconnect before sharing.')
        app.save_draft(p)
        packet=dict(kind='share_squad',token=uuid.uuid4().hex,snapshot=app.snapshot,
                    rules_id=app.rules_id,scene=squad.text())
        if target is not None:
            packet['target']=target
        check(len(packet['scene'])<=2**20,'Squad exceeds the transfer size limit.')
        atomic_json(path,dict(packet=packet,index=index,before=before,after=signature(kept)))
        b.sharing=True
    pending=json.loads(path.read_text(encoding='utf8'))
    check(signature(b.army)==pending['before'],'The sending draft changed. Restore it before retrying.')
    if getattr(app,'party_size',2)>2:
        destination=pending['packet'].get('target')
        check(type(destination) is int and 0<=destination<app.party_size and destination!=app.seat
              and app.party_members()[destination]['connected'],'The recipient is offline. Retry when they rejoin.')
    try:
        app.net.out.put_nowait(pending['packet'])
    except Full:
        message(p,'Connection busy. Retry share.')
        return
    message(p,'Waiting for your ally to accept. Retry share if the connection drops.')


def save_change(app,p,army):
    b=p.model
    old=b.draft.army
    b.draft.army=army
    b.version+=1
    try:
        app.save_draft(p)
    except Exception:
        b.draft.army=old
        b.version-=1
        raise
    b.history.clear()
    p.images.clear()
    p.drag=None


def deliver(app,p,packet,receipt):
    b=p.model
    before=signature(b.army)
    saved=None
    if receipt.exists():
        saved=json.loads(receipt.read_text(encoding='utf8'))
        if saved.get('done') or before==saved['after']:
            atomic_json(receipt,dict(done=True))
            return
        check(before==saved['before'],'Cannot confirm the earlier delivery.')
    check(not b.sharing,'Finish one share at a time.')
    scene=packet.get('scene')
    check(isinstance(scene,str) and len(scene)<=2**20,'Invalid squad.')
    squad=Army(scene)
    specs,cost=contents(app.rules,squad,resuming=saved is not None)
    check(within_cp(b.economy,b.used()+cost),'Not enough army CP.')
    merged=b.army.combine(squad)
    if saved is not None:
        check(signature(merged)==saved['after'],'The pending squad changed. Retry the original transfer.')
    names=' + '.join(p.title_for(key) for key in specs)
    unpriced=None in specs.values()
    check(confirm(p,names,receiving=True,sender=packet.get('sender') if getattr(app,'party_size',2)>2 else None),'Squad declined.')
    check(planning(app) and app.planner is p and before==signature(b.army),'The receiving draft changed.')
    app.save_draft(p)
    atomic_json(receipt,dict(before=before,after=signature(merged)))
    for key,unit in specs.items():
        if unit:
            b.units.setdefault(key,unit)
    save_change(app,p,merged)
    atomic_json(receipt,dict(done=True))
    p.selected=('army',len(merged.rows)-len(squad.rows))
    p.member=None
    p.notice=('Equipment received. Reserve only until the CP cost is known.' if unpriced else
              'Squad received in reserve. Select a stage and deploy.')
    p.refresh()


def event(app,packet,out):
    token=packet.get('token')
    if not isinstance(token,str) or not re.fullmatch('[0-9a-f]{32}',token):
        return
    p=app.planner
    folder=directory(app,out)
    if packet['kind']=='share_reply':
        if not p or not p.model.sharing or not planning(app):
            return
        path=folder/'pending.json'
        pending=json.loads(path.read_text(encoding='utf8'))
        if token!=pending['packet']['token'] or pending['packet'].get('target')!=packet.get('sender'):
            return
        b=p.model
        if packet.get('accepted') is True:
            check(signature(b.army)==pending['before'],'Draft changed before confirmation.')
            if 'group' in pending:
                # A previous version may already have delivered the entire
                # linked group. Only remove exactly what its ledger recorded.
                group=pending['group']
                kept=b.army.subset([None if i in group else s for i,(_,s,_) in enumerate(b.army.rows)])
            else:
                _,kept=split_share(b.army,pending['index'])
            check(signature(kept)==pending['after'],'Squad selection changed.')
            save_change(app,p,kept)
            p.notice='Squad sent to your ally’s reserve.'
        else:
            p.notice=str(packet.get('reason','Squad declined.'))[:140]
        path.unlink()
        b.sharing=False
        p.clear_selection()
        return
    receipt=folder/(token+'.json')
    reply=dict(kind='share_reply',token=token,accepted=False)
    if getattr(app,'party_size',2)>2:
        if packet.get('target')!=app.seat:
            return
        reply['target']=packet['sender']
    try:
        check(packet.get('snapshot')==app.snapshot and packet.get('rules_id')==app.rules_id,
              'Campaign changed. Reconnect and retry.')
        previous=json.loads(receipt.read_text(encoding='utf8')) if receipt.exists() else {}
        if previous.get('declined'):
            app.net.out.put_nowait(dict(reply,reason=previous['declined']))
            return
        if not previous.get('done'):
            check(planning(app),'Your ally needs to open Build Army first.')
            deliver(app,p,packet,receipt)
        reply['accepted']=True
    except (ValueError,OSError,IndexError,KeyError,StopIteration) as exc:
        # Once an import may have reached disk, never tell the sender to unlock a second copy.
        if receipt.exists():
            raise ValueError('Delivery unconfirmed. Reopen both builders and retry.') from exc
        reply['reason']=str(exc)[:140] or 'Transfer rejected.'
        atomic_json(receipt,dict(declined=reply['reason']))
    app.net.out.put_nowait(reply)
