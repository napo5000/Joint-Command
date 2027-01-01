"""A game-readable planning slot per local profile and host conquest."""
from copy import copy
from pathlib import Path
import hashlib
import os
import tempfile
import json
from decimal import Decimal

from conquest import Army, Save, PERSONAL, resource_keys, check, same_setting
from capacity import COMMANDERS, commander_count, resource_share, reserved
from slots import replace, atomic_json


def _share_path(host,out,folder):
    key=hashlib.sha256(repr((str(folder.resolve()),host.path.name,client_name(host))).encode()).hexdigest()
    return out/'Shares'/(key+'.json')


def _allocation(host,out):
    # Returns survive restarts. A verified lobby copy may have a different seed.
    folder=host.path.parent
    for state in out.glob('Joint */commanders.json'):
        if not (state.with_name('returned.txt').exists() or state.with_name('active').exists()):
            continue
        meta=json.loads(state.read_text(encoding='utf8'))
        if (meta.get('slot')==host.path.name and meta.get('profile')==str(folder.resolve())
                and host.info['seed'] in (meta['shared'].get('seed'),meta.get('lobby_seed'))
                and meta['shared'].get('army')==host.info['army']
                and meta['shared'].get('enemyArmy')==host.info['enemyArmy']):
            return commander_count(meta.get('commanders',COMMANDERS)),None
    folders=[folder]
    if folder.name.casefold()=='campaign' and folder.parent.name.isdigit():
        # The first undo restores the new campaign to the game profile.
        folders.append(out/'Campaigns'/folder.parent.name)
    for source in folders:
        path=_share_path(host,out,source)
        if path.is_file():
            grant=json.loads(path.read_text(encoding='utf8'))
            return commander_count(grant.get('commanders',COMMANDERS)),grant
    return None,None


def campaign_size(host,out):
    """None means the host has not reserved a party size yet."""
    return _allocation(host,out)[0]


def initial_grant(host, out, starting=None, commanders=COMMANDERS, *, rules=None):
    """Return each guest's share and lock the party size for this campaign."""
    commander_count(commanders)
    count,grant=_allocation(host,out)
    if count is not None:
        check(count==commanders,f'This campaign was allocated to {count} commanders.')
        return grant
    # A new campaign may require a purchase before GOH enables the first save.
    # Charge that purchase to the host, leaving the ally's starting share intact.
    balances=starting or host.info
    resources=resource_keys(rules)
    check(all(k in balances for k in resources),'Missing mod resource balance. Check this campaign and mod order.')
    grant={}
    credit={}
    for k in resources:
        amount=Decimal(str(balances[k]))
        share=resource_share(amount,commanders)
        grant[k]=format(share,'f')
        # Record the difference once, before the host makes any purchases.
        extra=share*commanders-amount
        if extra:
            credit[k]=format(extra,'f')
    if credit:
        grant['_rounding']=credit
    if commanders!=COMMANDERS:
        grant['commanders']=commanders
    atomic_json(_share_path(host,out,host.path.parent),grant)
    return grant


def host_draft_path(source,out,*,slot=None):
    key=hashlib.sha256(str((slot or source.path).resolve()).casefold().encode()).hexdigest()
    return out/'Host drafts'/key/(source.digest+'.json')


def _existing_draft(source,out):
    path=host_draft_path(source,out)
    if path.is_file():
        return path
    # On the first undo, GOH now holds the exact pre-merge save that was
    # originally staged outside its profile. Keep using that draft until edited.
    profile=source.path.parent.parent
    if source.path.parent.name.casefold()=='campaign' and profile.name.isdigit():
        staged=out/'Campaigns'/profile.name/source.path.name
        path=host_draft_path(source,out,slot=staged)
        if path.is_file():
            return path


def has_host_draft(source,out):
    return _existing_draft(source,out) is not None


def host_budget(source,grant,out):
    """Only the host's money is visible to the builder. Never edit the live slot."""
    draft=copy(source)
    draft.info=source.info.copy()
    for k,v in reserved(grant).items():
        draft.info[k]=format((Decimal(source.info[k])-v).normalize(),'f')
    path=_existing_draft(source,out)
    if path:
        data=json.loads(path.read_text(encoding='utf8'))
        check(data['grant']==grant,'Host allocation changed. Reopen the matching campaign.')
        draft.army=Army(data['scene'])
        draft.info.update(data['personal'])
    return draft


def save_host_budget(draft,grant,out,*,rules=None):
    personal={k:draft.info[k] for k in (*resource_keys(rules),'unlockedResearch') if k in draft.info}
    atomic_json(host_draft_path(draft,out),dict(grant=grant,personal=personal,scene=draft.army.text()))


def host_roster(draft,grant):
    """join() deducts the grant once. Restore it only on the transient merge input."""
    roster=copy(draft)
    roster.info=draft.info.copy()
    for k,v in reserved(grant).items():
        roster.info[k]=format(Decimal(draft.info[k])+v,'f')
    return roster


def grant_record(path,out):
    key=hashlib.sha256(str(path.resolve()).casefold().encode()).hexdigest()
    return out/'Client shares'/(key+'.json')


def client_name(host, *, seed=None):
    identity = [host.info[k] for k in ('seed', 'army', 'enemyArmy')]
    if seed is not None:
        identity[0]=seed
    # P2 keeps its existing path. Other seats can share a PC without aliases.
    seat=getattr(host,'commander',1)
    check(type(seat) is int and 1<=seat<=3,'Invalid client commander.')
    if seat!=1:
        identity.append(seat)
    return 'Client ' + hashlib.sha256(repr(identity).encode()).hexdigest()[:10]


def client_path(host, folder):
    return folder / (client_name(host).lower() + '.sav')


def planning_save(host, personal=None, faction=None, rules=None):
    draft = copy(host)
    draft.info = host.info.copy()
    if personal is None:
        faction=faction or host.info['army']
        if rules:
            check(faction in rules['factions'],'Faction unavailable with host rules.')
            draft.info.update(rules['economy']['start'])
            draft.info.pop('unlockedResearch',None)
        elif faction!=host.info['army']:
            draft.info.pop('unlockedResearch',None)
        draft.info['army']=faction
        draft.army = Army()
    else:
        for field in ('version', 'gameVersion', 'mods'):
            check(same_setting(field,host.info.get(field),personal.info.get(field)),
                  'Client army has different '+field+'. Check game version and mods.')
        if rules:
            check(personal.info['army'] in rules['factions'],'Faction unavailable with host rules.')
        for key in (*PERSONAL, *resource_keys(rules)):
            draft.info.pop(key, None)
            if key in personal.info:
                draft.info[key] = personal.info[key]
        draft.army = personal.army
    return draft


def sync_slot(host, folder, backups, *, faction=None, sending=False, rules=None, grant=None, reset_digest=None):
    """Read the latest in-game edits before overlaying the host's strategic state."""
    name = client_name(host)
    path = client_path(host, folder)
    local = Save(path) if path.exists() else None
    if local:
        check(local.info['name'].strip('"').lower()==name.lower() and
              local.info['seed']==host.info['seed'], 'Client slot belongs to another campaign.')
        check(int(local.info['playedGames'])<=int(host.info['playedGames']),
              'The host is behind your client save. Check the selected conquest.')
    if sending:
        check(local and any(stage==1 for _,stage,_ in local.army.rows),
              'Build your army, put a squad in stage I and save before syncing.')
    if reset_digest:
        check(local and local.digest==reset_digest and grant is not None,'Draft changed. Reconnect and try again.')
    draft = planning_save(host, None if reset_digest else local, faction, rules)
    if grant is not None and (not local or reset_digest):
        draft.info.update({k:grant[k] for k in resource_keys(rules)})
    if local:
        saved=replace(local, draft, backups)
    else:
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            new = draft.write(Path(tmp), name, draft.info, draft.army)
            os.link(new, path)  # Atomic creation without overwriting a concurrent save.
        saved=Save(path)
    if grant is not None and (not local or reset_digest):
        atomic_json(grant_record(path,backups.parent),grant)
    return saved
