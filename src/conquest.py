"""Conquest save adapter for two to four commanders. Never edit an input in place."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from decimal import Decimal
from collections import defaultdict
from copy import copy
import json
import hashlib
import re
import struct
import time
import uuid
import mod_stack
import shutil
from capacity import COMMANDERS, commander_count, reserved, resource_share, validate_party

RESOURCES = ('mp', 'ap', 'rp', 'sp')
PERSONAL = ('army', 'unlockedResearch')
SHARED = ('version', 'gameVersion', 'mods', 'enemyArmy', 'region', 'duration',
          'difficulty', 'resources', 'playedGames')


LOBBY_DRIFT = Decimal('0.1')


def goh_balance(total):
    """Serialize the team's temporary balance at GoH's six significant digits."""
    try:
        single=struct.unpack('<f',struct.pack('<f',float(total)))[0]
        rounded=Decimal(format(single,'.6g'))
    except ArithmeticError as exc:
        raise ValueError('Balance outside GoH range.') from exc
    check(rounded.is_finite() and (not total or rounded>0),'Balance outside GoH range.')
    return total if rounded==total else rounded


def same_balance(saved,original,*,tolerance=LOBBY_DRIFT):
    """Compare each resource separately, including pre-1.12 unrounded exports."""
    try:
        value,expected=Decimal(saved),Decimal(original)
        if not value.is_finite() or not expected.is_finite() or min(value,expected)<0:
            return False
        if value==expected:
            return True
        return abs(value-goh_balance(expected))<=tolerance
    except (ArithmeticError,ValueError,TypeError):
        return False


def resource_keys(rules=None):
    """Only the local mounted tier can opt a status field into sharing."""
    starts=(rules or {}).get('economy',{}).get('start',{})
    extra=tuple(key for key in starts if key not in RESOURCES)
    if not extra:
        return RESOURCES
    reserved_fields={key.lower() for key in (*PERSONAL,*SHARED,'seed','mapPoints','name','timestamp',
                     'attacking','fogofwar','manualControlMode','wonGames','roundsHistory','commanders')}
    for key in extra:
        check(re.fullmatch(r'[a-z][a-z0-9_]{0,31}',key) and key not in reserved_fields,
              'Invalid resource name in the campaign tier: '+key)
    return (*RESOURCES,*extra)


def deployment(host, guest, followups=(None,None)):
    return _deployment((host, guest), followups)


def _deployment(commanders, followups):
    """Each row is [native stage, P1 count, P2 count, ...]. Keep gaps intact."""
    plan=[]
    for stage in range(1,6):
        counts=[sum(s==stage for _,s,_ in save.army.rows)
                if pick in (None,stage) or stage==1 else 0
                for save,pick in zip(commanders,followups,strict=True)]
        if any(counts):
            plan.append([stage,*counts])
    return plan


HEX = re.compile(r'\b0x[0-9a-fA-F]+\b')
QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"')
SEAT = re.compile(r'\{Link\s+('+HEX.pattern+r')\s+\{('+HEX.pattern+r')\s+'+QUOTED.pattern+r'\}\}')
DEAD = '0xffffffff'
MID = re.compile(r'\{MID (\d+)\}')
SQUAD = re.compile(r'\{"([^"]+)" "(?:stage_([1-5]|specials)|)"((?:\s+0x[\da-fA-F]+)+)\}')


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def same_setting(key, a, b):
    return mod_stack.matches(a,b) if key=='mods' else a==b


def blocks(text, root):
    """Read one level of GEM's brace format, ignoring braces inside strings."""
    text = text.strip()
    start = '{' + root
    check(text.startswith(start) and text.endswith('}'), 'Expected ' + root)
    body = text[len(start):-1]
    depth = end = 0
    for m in re.finditer(r'"(?:[^"\\]|\\.)*"|[{}]', body):
        if m[0] == '{':
            if not depth:
                check(not body[end:m.start()].strip(), 'Unexpected data in ' + root)
                begin = m.start()
            depth += 1
        elif m[0] == '}':
            depth -= 1
            check(depth >= 0, 'Unexpected closing brace')
            if not depth:
                end = m.end()
                yield body[begin:end]
    check(not depth and not body[end:].strip(), 'Incomplete ' + root)


def wrap(root, parts, indent=1):
    sep = '\r\n' + '\t' * indent
    return '{' + root + ''.join(sep + x for x in parts) + sep[:-1] + '}'


def refs(s):
    return set(HEX.findall(QUOTED.sub('', s))) - {DEAD}


def row(name, stage, ids):
    return '{"%s" "%s"%s}' % (name, 'stage_specials' if stage == 6 else 'stage_' + str(stage) if stage else '', ids)


class Army:
    def __init__(self, scene=None):
        self.rows, self.parts = [], []
        if scene is None:
            return
        for part in blocks(scene, 'campaign'):
            tag = part[1:].split()[0].rstrip('}')
            if tag == 'CampaignSquads':
                for item in blocks(part, tag):
                    match = SQUAD.fullmatch(item)
                    check(match, 'Unsupported squad or special call-in: ' + item[:80])
                    self.rows.append((match[1], 6 if match[2]=='specials' else int(match[2] or 0), match[3]))
            else:
                check(tag in ('Human', 'Entity', 'Tags', 'Inventory', 'Slicer', 'Link'),
                      'Unknown campaign record: ' + tag)
                self.parts.append(part)
        self.validate()

    def validate(self):
        units = [next(iter(HEX.findall(p))) for p in self.parts
                 if p.startswith(('{Human ', '{Entity '))]
        owned = [i for _, _, ids in self.rows for i in HEX.findall(ids) if i != DEAD]
        check(sorted(units) == sorted(owned) and len(set(units)) == len(units),
              'Squad members and saved entities do not match.')
        for p in self.parts:
            check(refs(p) & set(units), 'Unattached record: ' + p[:60])

    def groups(self):
        """A saved Link can attach a crew and a vehicle from separate rows."""
        parent=list(range(len(self.rows)))
        row_for={unit:i for i,(_,_,ids) in enumerate(self.rows) for unit in refs(ids)}

        def root(i):
            while parent[i]!=i:
                parent[i]=parent[parent[i]]
                i=parent[i]
            return i

        for part in self.parts:
            if not part.startswith('{Link '):
                continue
            indices=[row_for[u] for u in refs(part) if u in row_for]
            for index in indices[1:]:
                parent[root(index)]=root(indices[0])
        result=defaultdict(list)
        for i in range(len(parent)):
            result[root(i)].append(i)
        return list(result.values())

    def group(self,index):
        index=range(len(self.rows))[index]
        return next(rows for rows in self.groups() if index in rows)

    def equipment(self):
        return {HEX.search(part)[0] for part in self.parts if part.startswith('{Entity ')}

    def dismounted(self,remove):
        """Detach only known human seats, clearing the tag when the last seat empties."""
        equipment=self.equipment()
        humans={HEX.search(p)[0] for p in self.parts if p.startswith('{Human ')}
        detached=set()
        occupied=set()
        result=copy(self)
        result.parts=[]
        for part in self.parts:
            if part.startswith('{Link '):
                seat=SEAT.fullmatch(part)
                if seat and seat[1] in humans and seat[2] in equipment and remove(seat[1],seat[2]):
                    detached.add(seat[2])
                    continue
                occupied.update(refs(part)&equipment)
            result.parts.append(part)
        empty=detached-occupied
        if empty:
            parts=[]
            for part in result.parts:
                if part.startswith('{Tags ') and refs(part)<=empty:
                    part=re.sub(r'\s+"\+garrisoned"','',part)
                    if '"' not in part:
                        continue
                parts.append(part)
            result.parts=parts
        return result

    def separate(self,index):
        """A card owns its saved row, including crew, but never a visiting squad."""
        selected=refs(self.rows[index][2])
        return self.dismounted(lambda human,hull:(human in selected)!=(hull in selected))

    def subset(self, assignments):
        # Each input row maps to a new stage or None to exclude it.
        result = Army()
        selected, omitted = set(), set()
        for (name, _, ids), stage in zip(self.rows, assignments, strict=True):
            if stage is None:
                omitted.update(refs(ids))
            else:
                selected.update(refs(ids))
                result.rows.append((name, stage, ids))
        for part in self.parts:
            linked = refs(part)
            if linked & selected:
                check(not linked & omitted, 'A crew or vehicle spans multiple armies. Regroup before splitting.')
                result.parts.append(part)
        result.validate()
        return result

    def text(self):
        self.validate()
        parts = self.parts.copy()
        if self.rows:
            parts.append(wrap('CampaignSquads', [row(*r) for r in self.rows], 2))
        return wrap('campaign', parts) + '\r\n'

    def combine(self, other):
        left, right = self.text(), other.text()
        taken = refs(left) | refs(right)
        free = (hex(n) for n in range(0x8000, 0xffff) if hex(n) not in taken)
        remap = {}
        for old in sorted(refs(left) & refs(right)):
            new = next(free, None)
            check(new, 'No remaining entity IDs')
            remap[old] = new
        used = set(MID.findall(QUOTED.sub('',left)))
        incoming = set(MID.findall(QUOTED.sub('',right)))
        # Ledger indices are 16-bit. A high mod MID must not push every
        # colliding guest or reserve MID outside the controller ledger.
        occupied = set(map(int,used | incoming))
        available = (n for n in range(1,65536) if n not in occupied)
        for old in sorted(used & incoming):
            new = next(available,None)
            check(new is not None,'No remaining mission IDs')
            remap['{MID '+old+'}'] = '{MID '+str(new)+'}'
        tokens = '|'.join((QUOTED.pattern,HEX.pattern,MID.pattern))
        rhs = Army(re.sub(tokens,lambda m: remap.get(m[0],m[0]),right))
        result = Army()
        result.rows = self.rows + rhs.rows
        result.parts = self.parts + rhs.parts
        result.parts.sort(key=lambda x: 0 if x.startswith(('{Human ', '{Entity ')) else 1)
        result.validate()
        return result


class Save:
    def __init__(self, path):
        self.path = Path(path)
        with self.path.open('rb') as f:
            self.digest=hashlib.file_digest(f,'sha256').hexdigest()
        with ZipFile(path) as archive:
            check(len(archive.namelist()) == len(set(archive.namelist())), 'Duplicate save records')
            check(sum(x.file_size for x in archive.infolist()) < 512*1024**2, 'Save exceeds 512 MB')
            self.files = {k: archive.read(k) for k in archive.namelist()}
        self.army = Army(self.files.pop('campaign.scn').decode('latin1'))
        self.info = {}
        for part in blocks(self.files.pop('status').decode('latin1'), 'saveinfo'):
            fields = part[1:-1].split(None, 1)
            key, value = fields[0], fields[1].strip() if len(fields)>1 else ''
            check(key not in self.info, 'Duplicate field ' + key)
            self.info[key] = value
        check(self.info.get('version') == '9', 'Only conquest save format 9 is supported.')
        for k in (*RESOURCES, 'army', 'seed', 'playedGames', 'mapPoints', 'gameVersion', 'enemyArmy'):
            check(k in self.info, 'Missing field ' + k)

    def summary(self):
        s = self.info
        return (f"{s['army'].upper()} vs {s['enemyArmy'].upper()}   /   {s.get('region','')}   /   "
                f"{s['playedGames']} battles\n" +
                '     '.join(k.upper() + ' ' + s[k] for k in RESOURCES) +
                '\n' + '     '.join(f"{label}  {sum(r[1]==i for r in self.army.rows)}"
                                    for i, label in enumerate(['Reserve','I','II','III','IV','V','Special'])))

    def write(self, folder, name, info, army):
        path = folder / (name.lower() + '.sav')
        info = dict(info, name='"' + name + '"', timestamp=str(int(time.time())))
        fields = ['{' + k + (('\r\n\t\t' + v + '\r\n\t') if k=='mods' and v else
                             ' ' + v if v else '') + '}' for k, v in info.items()]
        with ZipFile(path, 'x', ZIP_DEFLATED) as archive:
            archive.writestr('campaign.scn', army.text().encode('latin1'))
            for key, data in self.files.items():
                archive.writestr(key, data)
            archive.writestr('status', (wrap('saveinfo', fields)+'\r\n').encode('latin1'))
        verify = Save(path)
        check(verify.info == info and verify.army.text() == army.text() and verify.files == self.files,
              'Export verification failed')
        return path


def output(parent, label, writer):
    folder = Path(parent) / label
    folder.mkdir(parents=True, exist_ok=False)
    try:
        return writer(folder)
    except Exception:
        outputs={'commanders.json', label.lower()+'.sav'}
        outputs.update(f'p{i} {label.lower()}.sav' for i in range(1,5))
        for p in folder.iterdir():
            if p.name in outputs:
                p.unlink()
        folder.rmdir()
        raise


def join(host, guest, parent, followups=(None,None), *, rules=None, revision=None, grant=None, orders='',native=False):
    return join_party(host,[guest],parent,rules=rules,revisions=[revision],grant=grant,
                      orders=orders,native=native,followups=followups)


def join_party(host, guests, parent, *, rules, revisions, grant, orders='',native=False, followups=None):
    """Combine confirmed guests in seat order, independent of connection order."""
    resources=resource_keys(rules)
    saves=(host,*guests)
    count=commander_count(len(saves))
    check(len(revisions)==count-1,'Missing commander revision.')
    check(count==2 or not orders,'The two-player mission script does not support extra commanders.')
    if grant is not None:
        check(grant.get('commanders',COMMANDERS)==count,'Party size differs from the initial allocation.')
    if followups is None:
        followups=(None,)*count
    paths=[]
    for a in saves:
        if hasattr(a,'path'):
            check(not any(a.path.samefile(p) for p in paths),'Pick distinct commander saves.')
            paths.append(a.path)
        for key in SHARED:
            check(same_setting(key,host.info.get(key),a.info.get(key)), 'Campaigns differ in ' + key)
    # The game sees the host vs. the AI. Ally ownership follows commander
    # seats and assigned squad IDs, independent of the army's nation.
    check(host.info['army']!=host.info['enemyArmy'],'Choose different host and AI factions.')
    if rules is not None:
        validate_party(host,saves[1:],rules)
    plan=_deployment(saves,followups)
    players, deployed, originals = [], [], []
    for i, save in enumerate(saves):
        for key in resources:
            check(key in save.info and re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)',save.info[key]),
                  'Missing or invalid campaign balance for '+key.upper()+'. Check game and mod versions.')
        stages = [r[1] for r in save.army.rows]
        check(1 in stages, f'Commander {i+1} needs a squad in stage I.')
        check(followups[i] in (None,2,3,4,5), 'Invalid follow-up stage')
        active = {row[0]:row[0] for row in plan if row[i+1]}
        # Returned saves can still seat a soldier on equipment in a different
        # wave or in reserve. Dismount the visitor on the export copy only.
        waves={unit:active.get(s) for _,s,ids in save.army.rows for unit in refs(ids)}
        army=save.army.dismounted(lambda human,hull: waves[human]!=waves[hull])
        for group in army.groups():
            if len({active.get(stages[j]) for j in group})>1:
                name=next(save.army.rows[j][0] for j in group if stages[j] in active)
                raise ValueError(f'Commander {i+1}: {name} has an unsupported link across deployment stages.')
        originals.extend(i for s in stages if s in active)
        deployed.append(army.subset([active.get(s) for s in stages]))
        reserve = army.subset([None if s in active else s for s in stages])
        players.append(dict(personal={k:save.info[k] for k in (*PERSONAL,*resources) if k in save.info},
                            reserve=reserve.text()))
    combined = deployed[0]
    for army in deployed[1:]:
        combined=combined.combine(army)
    from joint_orders import clear,register
    from debrief import roster_stats
    from evacuation import recover, recover_legacy
    from maintenance import finish_repairs
    players[0]['roster_stats']=roster_stats(host.army)
    clear(combined)
    combined.parts=finish_repairs(combined.parts)
    recover(combined)
    recover_legacy(combined, parent, host.info, preparing=True)
    info = host.info.copy()
    # Each guest already paid out of their share. Deduct all guest grants once
    # from the transient copy, preserving the original slot for Undo.
    allocation=reserved(grant)
    for key in resources:
        if grant is not None:
            check(key in allocation,'Resource allocation changed. Use the original campaign rules.')
            balance=Decimal(host.info[key])-allocation[key]
            check(balance>=0, f'Host spent the reserved {key.upper()} share. Restore the balance before preparing.')
            players[0]['personal'][key]=format(balance,'f')
        check(all(Decimal(p['personal'][key])>=0 for p in players), 'Invalid '+key.upper()+' balance.')
        # Only the combined GoH export uses the game's save precision.
        total=sum(Decimal(p['personal'][key]) for p in players)
        info[key]=format(goh_balance(total),'f')
    unlocks = info.get('unlockedResearch', '')
    for n in range(2, max(r[1] for r in combined.rows)+1):
        tech = f'"reinforcement_stage_{n}"'
        if tech not in unlocks:
            unlocks += ('\r\n\t\t' if unlocks else '') + '{' + tech + '}'
    info['unlockedResearch'] = unlocks
    label = 'Joint ' + uuid.uuid4().hex[:8]
    roster = [[name, wave, ids, owner] for (name,wave,ids),owner
              in zip(combined.rows, originals, strict=True)]
    state = dict(format=4, name=label, players=players, roster=roster, plan=plan,
                 commanders=count,revisions=list(revisions),revision=revisions[0],
                 battle_start={k:info[k] for k in resources},
                 shared={k:info.get(k) for k in (*SHARED, 'seed', 'army')})
    def write(folder):
        if native:
            # The host runtime uses the game's transfer action. No mission
            # override and no fixed player number are needed for this path.
            state['native']=uuid.uuid4().hex[:12]
            register(combined,roster,state['native'])
        elif orders:
            register(combined,roster)
            key=orders.split('|')[0]
            check(re.fullmatch(r'JointCommand|mod_[0-9]+',key),'Invalid assignment mod.')
            original=info.get('mods','')
            if key.lower() not in [m.lower() for m in re.findall(r'"([^":]+):',original)]:
                info['mods']=('"'+key+':0"\r\n\t\t'+original).strip()
            state.update(orders=orders,battle_mods=info['mods'])
        path = host.write(folder, label, info, combined)
        (folder / 'commanders.json').write_text(json.dumps(state, indent=2), encoding='utf8')
        return path
    return output(parent, label, write)


def read_state(path, battle):
    state = json.loads(Path(path).read_text(encoding='utf8'))
    count=commander_count(state.get('commanders',COMMANDERS))
    check(state['format'] in (1,2,3,4) and len(state['players']) == count, 'Invalid commander file')
    if count>2:
        check(state['format']==4 and len(state.get('revisions',[]))==count-1
              and all(isinstance(row,list) and len(row)==4 and type(row[3]) is int
                      and 0<=row[3]<count for row in state['roster']),
              'Invalid commander assignments.')
    for k, v in state['shared'].items():
        if k=='seed':
            continue
        if k == 'mods':
            from slots import battle_mods_match
            check(battle_mods_match(battle,Path(path),state,result=True), 'Campaign mods changed')
            continue
        expected = str(int(v)+1) if k == 'playedGames' else v
        check(battle.info.get(k) == expected, 'Wrong result or campaign: ' + k + ' must be ' + str(expected))
    check(battle.info['name'].strip('"').lower() == state['name'].lower(), 'Pick the matching Joint save after battle.')
    original=state['shared']['seed']
    if battle.info['seed'] not in (original,state.get('lobby_seed')):
        from slots import result_copy
        check(result_copy(battle,Path(path),state),
              'Wrong result or campaign: seed must be ' + str(original))
        state['lobby_seed']=battle.info['seed']
    controls=Path(path).with_name('control.json')
    if state.get('native') and controls.is_file():
        try:
            evidence=json.loads(controls.read_text(encoding='utf8'))
        except (OSError,ValueError):
            # An incomplete observation must never block campaign recovery.
            evidence=None
        if (isinstance(evidence,dict) and evidence.get('digest')==battle.digest
                and evidence.get('round')==state['native'] and isinstance(evidence.get('owners'),dict)):
            state['controllers']={key:value for key,value in evidence['owners'].items()
                                  if type(value) is int and 0<=value<count}
    return state


def personal_stage(state, squad):
    name, wave, ids = squad
    if not wave:
        return 0
    if state['format'] == 4:
        if state.get('native') and not any(row[0]==name and row[1]==wave for row in state['roster']):
            return 0
        return wave
    if state['format'] == 1:
        return (wave+1)//2
    candidates = [(members,stage) for unit,w,members,stage in state['roster']
                  if unit == name and w == wave]
    # A surviving crew or vehicle can identify a squad even after casualties.
    matched = {stage for members,stage in candidates if refs(members) & refs(ids)}
    stages = matched or {stage for _,stage in candidates}
    # Never guess between identical squads whose IDs were rebuilt by the game.
    return next(iter(stages)) if len(stages)==1 else 0


def ownership(state, army, reserve=None):
    """Resolve survivors independently of return order. None requires review."""
    return return_plan(state,army,reserve)[1]


def return_plan(state, army, reserve=None):
    """Use the same post-battle seating for ownership review and the final split."""
    working=copy(army)
    owners=_owners(state,working,reserve)
    return working,owners


def _owners(state, army, reserve):
    if state.get('native'):
        from debrief import native_owners
        return native_owners(state,army,reserve)
    owners=[]
    for name,wave,ids in army.rows:
        if not wave:
            owners.append(None)
        elif state['format']<3:
            owners.append((wave+1)%2)
        elif state['format']==3:
            check(wave<=len(state['plan']), 'Unexpected call-in slot in battle result.')
            owners.append(state['plan'][wave-1][0])
        else:
            candidates=[(members,owner) for unit,w,members,owner in state['roster']
                        if unit==name and w==wave]
            surviving=refs(ids)
            matches={owner for members,owner in candidates if refs(members)&surviving}
            possible=matches or {owner for _,owner in candidates}
            owners.append(next(iter(possible)) if len(possible)==1 else None)
    from debrief import resolve_groups
    return resolve_groups(state,army,owners,reserve)


def split(battle, state_path, parent, reserve_owners):
    state = read_state(state_path, battle)
    check(all(s != 6 for _,s,_ in battle.army.rows), "Unexpected special call-in in battle result")
    reserve=set()
    returning,resolved=return_plan(state,battle.army,reserve)
    from evacuation import recover, recover_legacy
    returning.parts = returning.parts.copy()
    recover(returning)
    recover_legacy(returning, Path(state_path).parent, battle.info)
    count=len(state['players'])
    check(len(reserve_owners)==resolved.count(None),
          'Assign every unresolved squad.')
    owners=iter(reserve_owners)
    assigned=[next(owners) if owner is None else owner for owner in resolved]
    check(all(type(x) is int and 0<=x<count for x in assigned),'Assign every unresolved squad.')
    check(all(len({assigned[i] for i in group})==1 for group in returning.groups()),
          'Keep each vehicle and its linked crew together.')
    label = 'Round ' + str(battle.info['playedGames']) + ' ' + uuid.uuid4().hex[:8]
    baseline=state.get('lobby_start',state.get('battle_start',state['players'][0]['personal']))
    rewards={}
    for k in state.get('battle_start',RESOURCES):
        check(k in battle.info,'The game did not return the '+k.upper()+' balance. Check campaign mods.')
        # If we missed lobby creation, a rounded but otherwise unchanged
        # resource is neither a reward nor evidence of spending.
        delta=Decimal(battle.info[k])-Decimal(baseline[k])
        # A real, small positive reward is still spendable. Allow residual
        # negative drift, but never turn a lobby rewrite into a reward.
        if same_balance(battle.info[k],baseline[k],tolerance=LOBBY_DRIFT if delta<0 else 0):
            delta=Decimal(0)
        check(delta >= 0, f'{k.upper()} decreased. Use the post-battle save before spending or resupplying.')
        rewards[k] = resource_share(delta,count)
    def write(folder):
        paths = []
        for i, player in enumerate(state['players']):
            info = battle.info.copy()
            if 'lobby_seed' in state:
                # Client slot names and first-share records use the original seed.
                info['seed']=state['shared']['seed']
            if state['shared'].get('mods') is None:
                info.pop('mods', None)
            else:
                info['mods'] = state['shared']['mods']
            info.pop('unlockedResearch', None)
            info.update(player['personal'])
            for k in rewards:
                info[k] = format((Decimal(info[k]) + rewards[k]).normalize(), 'f')
            stages = [(0 if index in reserve else personal_stage(state,squad)) if owner==i else None
                      for index,(squad,owner) in enumerate(zip(returning.rows,assigned))]
            army = returning.subset(stages).combine(Army(player['reserve']))
            from joint_orders import clear
            clear(army)
            paths.append(battle.write(folder, f'P{i+1} {label}', info, army))
        return paths
    return output(parent, label, write)


def install(source, campaign):
    target = Path(campaign) / source.name
    with target.open('xb') as out:
        try:
            with source.open('rb') as src:
                shutil.copyfileobj(src, out)
        except Exception:
            out.close()
            target.unlink()
            raise
    return target
