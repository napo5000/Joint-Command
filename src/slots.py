from pathlib import Path
import os,hashlib,tempfile,shutil,json
from decimal import Decimal
import re
from conquest import Save,blocks,check,read_state,refs,same_balance


def fingerprint(path):
    with open(path,'rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def _atomic_text(path, text):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        new=Path(folder)/path.name
        with new.open('w',encoding='utf8') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(new,path)


def atomic_json(path, data):
    _atomic_text(path,json.dumps(data,indent=2))


class _ChangedBeforeCommit(ValueError):
    pass


def replace(local, updated, backups, before_commit=None, *, exact=False, connected=None):
    """Preserve the chosen slot's name, and never replace a changed snapshot."""
    path=local.path
    check(not path.is_symlink() and path.suffix.lower()=='.sav','Choose a local campaign.')
    check(local.digest==fingerprint(path),'Campaign changed. Refresh before syncing.')
    backups.mkdir(parents=True,exist_ok=True)
    name=local.info['name'].strip('"')
    check(name and not any(c in name for c in '/\\:*?"<>|'),'Unsupported campaign name')
    backup=backups/(local.digest+'.sav')
    if not backup.exists():
        with tempfile.TemporaryDirectory(dir=backups) as folder:
            copy=Path(folder)/backup.name
            with path.open('rb') as src,copy.open('xb') as dst:
                shutil.copyfileobj(src,dst)
                dst.flush()
                os.fsync(dst.fileno())
            check(fingerprint(copy)==local.digest,'Could not verify backup')
            os.replace(copy,backup)
    else:
        check(fingerprint(backup)==local.digest,'Could not verify backup')
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        if exact:
            # Undo must preserve the source digest used by saved drafts and transfers.
            check(updated.info.get('name')==local.info['name'],'The backup belongs to a different campaign.')
            new=Path(folder)/path.name
            shutil.copyfile(updated.path,new)
            check(fingerprint(new)==updated.digest,'The backup changed during restoration.')
        else:
            new=updated.write(Path(folder),name,updated.info,updated.army)
        if before_commit:
            with new.open('rb+') as f:
                os.fsync(f.fileno())
            before_commit(fingerprint(new))
        if fingerprint(path)!=local.digest:
            raise _ChangedBeforeCommit('The game just saved. Refresh and retry.')
        # The only check after hashing is an in-memory connection check.
        if connected and not connected():
            raise _ChangedBeforeCommit('A player disconnected. Reconnect and select Ready again.')
        os.replace(new,path)
    return Save(path)


def _matches(local,meta):
    return _matches_path(local.path,meta)


def _matches_path(path,meta):
    return (meta.get('slot')==path.name and
            meta.get('profile')==str(path.parent.resolve()))


def battle_mods_match(current,state,meta,*,result=False):
    """Recognize GoH's activation-order rewrite only in this round's host slot."""
    from mod_stack import identity
    expected=identity(meta.get('battle_mods',meta['shared'].get('mods')),ignore_capacity=result)
    saved=identity(current.info.get('mods'),ignore_capacity=result)
    if saved not in (expected,expected[::-1]):
        return False
    if saved==expected and meta.get('battle_mods'):
        # A legacy assignment layer can be present only in the battle export.
        return True
    # A real reorder of two mods can look exactly like either representation.
    # Use the profile as independent evidence. Without it keep strict matching.
    profile=current.path.parent.parent
    if (len(expected)<2 or meta.get('format')!=4 or not _matches(current,meta)
            or current.path.parent.name.lower()!='campaign' or profile.parent.name.lower()!='profiles'
            or not state.with_name('active').is_file()
            or any(state.with_name(name).exists() for name in ('cancelled','returned.txt'))):
        return saved==expected
    from operation import active_mods
    unknown=object()
    active=active_mods(profile.parent.parent,profile.name,unknown=unknown)
    if active is unknown:
        return saved==expected
    return identity(active,ignore_capacity=result)==expected[::-1]


def _finish(state, change):
    """Publish the session marker only after its matching slot was installed."""
    active_file=state.with_name('active')
    if change['operation']=='prepare':
        _atomic_text(active_file,change['after'])
    elif change['operation']=='return':
        guest=Path(change['guest'])
        check(guest.resolve().is_relative_to(state.parent.parent.resolve()) and
              fingerprint(guest)==change['guest_digest'],
              'Ally result changed. Check the session backups before returning armies.')
        if 'results' in change:
            for row in change['results']:
                path=Path(row['path'])
                check(path.resolve().is_relative_to(state.parent.parent.resolve()) and
                      fingerprint(path)==row['digest'],'Player result changed. Check the session backups.')
            atomic_json(state.with_name('returns.json'),change['results'])
        _atomic_text(state.with_name('returned.txt'),str(guest))
    elif change['operation']=='undo':
        active_file.rename(state.with_name('cancelled'))
    else:
        raise ValueError('Unknown campaign update. Check the session backups.')


def _update(local,updated,state,operation,guard=None,connected=None,**details):
    journal=state.with_name('slot-change.json')
    check(not journal.exists(),'A campaign update is pending. Refresh before continuing.')
    change=dict(operation=operation,before=local.digest,**details)
    def record(digest):
        # A GOH menu/log check can take time. Run it before the final
        # fingerprint so a concurrent game save always wins.
        if guard:
            guard()
        change['after']=digest
        atomic_json(journal,change)
    try:
        result=replace(local,updated,state.parent/'backups',before_commit=record,exact=operation=='undo',
                       connected=connected)
    except _ChangedBeforeCommit:
        # Only this process knows the swap never happened. After a crash
        # the next launch must instead check the live slot against the journal.
        journal.unlink(missing_ok=True)
        raise
    _finish(state,change)
    journal.unlink()
    return result


def reconcile(local,out):
    """Finish an interrupted slot change without repeating a split or a swap."""
    _reconcile_path(local.path,out)


def _reconcile_path(path,out):
    for journal in out.glob('Joint */slot-change.json'):
        state=journal.with_name('commanders.json')
        if not _matches_path(path,json.loads(state.read_text(encoding='utf8'))):
            continue
        change=json.loads(journal.read_text(encoding='utf8'))
        marker={'prepare':'active','return':'returned.txt','undo':'cancelled'}[change['operation']]
        if not state.with_name(marker).exists():
            current=fingerprint(path) if os.path.lexists(path) else None
            if current==change['after']:
                _finish(state,change)
            else:
                check(current==change['before'],
                      'Campaign changed during an interrupted update. Check the session backups.')
        journal.unlink()


def prepare_slot(local,path,guard=None,*,connected=None):
    state=path.with_name('commanders.json')
    meta=json.loads(state.read_text(encoding='utf8'))
    meta.update(name=local.info['name'].strip('"'),slot=local.path.name,
                original=local.digest,profile=str(local.path.parent.resolve()))
    atomic_json(state,meta)
    return _update(local,Save(path),state,'prepare',guard=guard,connected=connected)


def publish_new(local,path,target,guard=None):
    """Install the first combined roster without ever exposing a blank slot."""
    state=path.with_name('commanders.json')
    meta=json.loads(state.read_text(encoding='utf8'))
    name=local.info['name'].strip('"')
    check(target.name==local.path.name==name.lower()+'.sav','Unexpected campaign name.')
    check(not os.path.lexists(target),'GOH already has a campaign with this name.')
    # A crash after recording the first publication but before os.link leaves
    # no slot for active() to reconcile. Resolve it while "before" is still None.
    _reconcile_path(target,state.parent.parent)
    target.parent.mkdir(parents=True,exist_ok=True)
    backups=state.parent/'backups'
    backups.mkdir(exist_ok=True)
    backup=backups/(local.digest+'.sav')
    shutil.copyfile(local.path,backup)
    check(fingerprint(backup)==local.digest,'Planning save changed during preparation.')
    meta.update(name=name,slot=target.name,original=local.digest,profile=str(target.parent.resolve()))
    atomic_json(state,meta)
    combined=Save(path)
    journal=state.with_name('slot-change.json')
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        new=combined.write(Path(folder),name,combined.info,combined.army)
        change=dict(operation='prepare',before=None,after=fingerprint(new))
        atomic_json(journal,change)
        try:
            if guard:
                guard()
            os.link(new,target)
        except Exception:
            journal.unlink()
            raise
        _finish(state,change)
        journal.unlink()
    return Save(target)


def complete_return(battle,state,paths,guard=None):
    """Retain P2's verified result before replacing the combined slot with P1."""
    check(_matches(battle,json.loads(state.read_text(encoding='utf8'))),
          'Battle belongs to another campaign slot.')
    check(state.with_name('active').exists() and not state.with_name('returned.txt').exists(),
          'This battle is no longer awaiting a return.')
    host,*guests=map(Save,paths)
    check(len(guests)+1==json.loads(state.read_text('utf8')).get('commanders',2),
          'Missing player result.')
    guest=guests[0]
    results=[]
    for index,save in enumerate(guests,2):
        check(save.path.resolve().is_relative_to(state.parent.parent.resolve()) and
              (len(guests)==1 or save.path.name.startswith(f'p{index} round ')),
              'Unexpected player result path.')
        results.append(dict(path=str(save.path.resolve()),digest=save.digest))
    check(guest.path.resolve().is_relative_to(state.parent.parent.resolve()),
          'Ally result is outside the session folder.')
    return _update(battle,host,state,'return',guard=guard,guest=str(guest.path.resolve()),
                   guest_digest=guest.digest,results=results)


def _map_layout(save,*,finished=False):
    """Compare strategic locations, ignoring GEM formatting and rolled fields."""
    dynamic={'reward','risk'}
    if finished:
        dynamic.add('ownerTeam')
    points=[]
    for point in blocks('{mapPoints '+save.info['mapPoints']+'}', 'mapPoints'):
        fields={}
        for field in blocks(point,''):
            key,*value=re.findall(r'"(?:[^"\\]|\\.)*"|[{}]|[^\s{}"]+',field[1:-1])
            check(key not in fields,'Duplicate campaign map field.')
            if key not in dynamic:
                fields[key]=tuple(value)
        check(fields.get('name'),'Missing campaign location.')
        points.append(fields)
    check(points,'Missing campaign map.')
    return points


def result_copy(current,state,meta):
    """Prove a missed lobby rewrite from this round's surviving entity tags.

    read_state checks the next day, campaign name and shared settings first.
    GOH can reassign entity IDs and remove entire squads during the battle.
    """
    from joint_orders import MARK,all_markers
    seed=current.info['seed']
    if (meta.get('format')!=4 or not meta.get('native') or 'lobby_seed' in meta
            or not _matches(current,meta) or not re.fullmatch(r'[0-9]{1,10}',seed)
            or int(seed)>0xffffffff or not state.with_name('active').is_file()
            or any(state.with_name(name).exists() for name in ('cancelled','returned.txt'))):
        return False
    export=state.with_name(state.parent.name.lower()+'.sav')
    if not export.is_file():
        return False
    markers=all_markers(meta['roster'],meta['native'])
    expected={markers[unit]:name for name,_,ids,_ in meta['roster'] for unit in refs(ids)}
    survivors={unit:name for name,_,ids in current.army.rows for unit in refs(ids)}
    seen=set()
    for part in current.army.parts:
        if not part.startswith('{Tags '):
            continue
        tags=MARK.findall(part)
        if not tags:
            continue
        units=refs(part)
        if len(tags)!=1 or len(units)!=1:
            return False
        unit=units.pop()
        if unit in seen or unit not in survivors or expected.pop(tags[0],None)!=survivors[unit]:
            return False
        seen.add(unit)
    return bool(seen) and _map_layout(Save(export),finished=True)==_map_layout(current,finished=True)


def confirm_result(current,state,*,source=None):
    """Pin a proven lobby seed even if GOH saved the battle before our first poll."""
    raw=state.read_bytes()
    verified=read_state(state,current)
    meta=json.loads(raw)
    if 'lobby_seed' in verified and 'lobby_seed' not in meta:
        source=source or current
        check(fingerprint(source.path)==current.digest and raw==state.read_bytes()
              and state.with_name('active').is_file() and not state.with_name('returned.txt').exists(),
              'Campaign changed while verifying the battle.')
        meta['lobby_seed']=verified['lobby_seed']
        atomic_json(state,meta)


def lobby_copy(current,state,meta):
    """GOH reserializes the combined army and rolls the seed on lobby creation."""
    if (meta.get('format')!=4 or not _matches(current,meta) or not current.info['seed'].isdigit()
            or current.digest==state.with_name('active').read_text()
            or current.info['name'].strip('"').casefold()!=meta['name'].casefold()
            or any(current.info.get(k)!=v for k,v in meta['shared'].items() if k not in ('seed','mods'))
            or not battle_mods_match(current,state,meta)
            or any(not same_balance(current.info.get(k),v) for k,v in meta['battle_start'].items())
            or [list(row) for row in current.army.rows]!=[row[:3] for row in meta['roster']]):
        return False
    export=state.with_name(state.parent.name.lower()+'.sav')
    if not export.is_file():
        return False
    prepared=Save(export)
    def entities(save):
        return sorted(re.findall(r'\{(Human|Entity) "([^"]+)" (0x[\da-fA-F]+)',save.army.text()))
    return (prepared.files==current.files and _map_layout(prepared)==_map_layout(current)
            and entities(prepared)==entities(current))


def remember_lobby(current,state,meta):
    """Keep player balances exact. Measure rewards from what GoH actually loaded."""
    changes={}
    if current.info['seed']!=meta['shared']['seed']:
        changes['lobby_seed']=current.info['seed']
    start={k:current.info[k] for k in meta['battle_start']}
    if 'lobby_start' in meta or any(Decimal(val)!=Decimal(meta['battle_start'][k]) for k,val in start.items()):
        changes['lobby_start']=start
    if any(meta.get(k)!=v for k,v in changes.items()):
        meta.update(changes)
        atomic_json(state,meta)


def verify_prepared(current,state):
    if current.digest==state.with_name('active').read_text():
        return True
    meta=json.loads(state.read_text(encoding='utf8'))
    if not lobby_copy(current,state,meta) or fingerprint(current.path)!=current.digest:
        return False
    remember_lobby(current,state,meta)
    return True


def active(local,out):
    reconcile(local,out)
    for state in out.glob('Joint */commanders.json'):
        if (state.with_name('returned.txt').exists() or state.with_name('cancelled').exists()
                or not state.with_name('active').exists()):
            continue
        meta=json.loads(state.read_text(encoding='utf8'))
        if _matches(local,meta):
            if local.info['seed'] in (meta['shared'].get('seed'),meta.get('lobby_seed')):
                return state
            # A restarted or disconnected host may see the lobby only once.
            # Record the validated map seed before the game overwrites it with a result.
            if local.digest!=state.with_name('active').read_text() and verify_prepared(local,state):
                return state
            if (int(local.info['playedGames'])==int(meta['shared']['playedGames'])+1
                    and fingerprint(local.path)==local.digest):
                try:
                    confirm_result(local,state)
                except ValueError:
                    continue
                return state


def resolve_campaign(saved,target,out):
    """Continue uses the original campaign seed even after a verified lobby rewrite."""
    if not target.exists():
        return saved,None
    current=Save(target)
    state=active(current,out)
    seed=json.loads(state.read_text(encoding='utf8'))['shared']['seed'] if state else current.info['seed']
    check(seed==saved.info['seed'],'A different GOH campaign uses this name. The save was left untouched.')
    return current,state


def restore(local,state):
    meta=json.loads(state.read_text(encoding='utf8'))
    current=Save(local.path)
    check(_matches(current,meta) and current.digest==state.with_name('active').read_text(),
          'The game changed this slot. Automatic undo is unavailable.')
    original=Save(state.parent/'backups'/(meta['original']+'.sav'))
    check(original.digest==meta['original'],'Invalid backup')
    return _update(current,original,state,'undo')
