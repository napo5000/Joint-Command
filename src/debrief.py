"""Resolve a finished Conquest save and summarize the personal result."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re

from conquest import Army,HEX,MID,QUOTED,RESOURCES,refs
from joint_orders import MARK,registrations


def controllers(army,ledger):
    """Use game mission IDs, never a guessed seat or the saved Player field."""
    if len(ledger)!=65536:
        return {}
    found={}
    counts=Counter()
    for part in army.parts:
        if not part.startswith(('{Human ','{Entity ')):
            continue
        ids=MID.findall(QUOTED.sub('',part))
        unit=re.match(r'^\{(?:Human|Entity) "[^"]+" (0x[\da-fA-F]+)',part)
        if unit and len(ids)==1 and ids[0].isdigit() and len(ids[0])<=5:
            mid=int(ids[0])
            counts[mid]+=1
            if 0<mid<len(ledger) and ledger[mid] in (1,2,3,4,6,7,8):
                found[unit[1]]=mid
    # 1..4 are observed owners. 6..8 identify registered guest soldiers
    # even if GOH has yet to transfer them out of host control.
    return {unit:ledger[mid]-(5 if ledger[mid]>=6 else 1)
            for unit,mid in found.items() if counts[mid]==1}


def native_owners(state,army,reserve=None):
    """Save indices get recycled. Prefer battle-specific marks, then observed control."""
    roster=state['roster']
    tag_owner={tag:owner for owner in range(state.get('commanders',2))
               for tag in registrations(roster,state['native'],owner)[0].values()}
    marked=defaultdict(set)
    equipment=set()
    for part in army.parts:
        if part.startswith('{Entity '):
            match=re.match(r'^\{Entity "[^"]+" (0x[\da-fA-F]+)',part)
            if match:
                equipment.add(match[1])
        if part.startswith('{Tags '):
            for tag in MARK.findall(part):
                if tag in tag_owner:
                    for unit in refs(part):
                        marked[unit].add(tag_owner[tag])
    controlled=state.get('controllers',{})
    result=[]
    uncertain=set()
    original=Counter((unit,stage) for unit,stage,_,_ in roster)
    returned=Counter((unit,stage) for unit,stage,_ in army.rows)
    protected=set()
    extras=set()
    for name,wave,ids in army.rows:
        members=refs(ids)
        index=len(result)
        if any(marked[u] for u in members):
            protected.add(index)
        # A tagged survivor remains its original commander's. A newly
        # captured vehicle follows its last verified controller, even if
        # soldiers from both armies crewed it.
        vehicle=members & equipment
        if vehicle:
            # Don't infer an unmarked vehicle's owner from its crew or
            # its model. The same type can be captured during the battle.
            known=set()
            for unit in vehicle:
                proof=marked[unit] or ({controlled[unit]} if unit in controlled else set())
                if len(proof)!=1:
                    uncertain.add(index)
                known.update(proof)
            # Captures can reuse a deployed model and stage. A controller
            # proves ownership, but does not give the extra hull a call-in.
            if not any(marked[u] for u in vehicle) and (
                    returned[name,wave]>original[name,wave] or
                    not any(n==name and w==wave and owner in known for n,w,_,owner in roster)):
                extras.add(index)
        else:
            known=({p for u in members for p in marked[u]} or
                   {controlled[u] for u in members if u in controlled})
        if not known and not vehicle and wave and returned[name,wave]<=original[name,wave]:
            known={owner for unit,stage,_,owner in roster if unit==name and stage==wave}
        if known and len(known)>1:
            uncertain.add(len(result))
        result.append(next(iter(known)) if known and len(known)==1 else None)
    return resolve_groups(state,army,result,reserve,uncertain,protected,extras)


def _dismount_borrowed_crew(army,equipment,captures,originals):
    """A temporary seat does not transfer a deployed squad with a captured hull."""
    hulls={u for i in captures for u in refs(army.rows[i][2]) if u in equipment}
    if not hulls:
        return
    soldiers={u for i in originals-captures for u in refs(army.rows[i][2]) if u not in equipment}
    detached=set()
    occupied=set()
    parts=[]
    for part in army.parts:
        if part.startswith('{Link '):
            units=refs(part)
            targets=units & hulls
            if targets and len(units)==2 and units & soldiers:
                detached.update(targets)
                continue
            if units-equipment:
                occupied.update(targets)
        parts.append(part)
    if not detached:
        return
    empty=detached-occupied
    army.parts=[]
    for part in parts:
        if part.startswith('{Tags ') and refs(part) <= empty:
            part=re.sub(r'\s+"\+garrisoned"','',part)
            if '"' not in part:
                continue
        army.parts.append(part)
    army.validate()


def resolve_groups(state,army,owners,reserve=None,uncertain=(),protected=(),extras=()):
    """Unclaimed equipment belongs in host reserve, together with its crew."""
    equipment=army.equipment()
    roster={(r[0],r[1]) for r in state.get('roster',())}
    if state['format']==4:
        # Separate only deployed personnel from newly acquired equipment.
        # Actual captured crews, ordinary vehicles and their links stay intact.
        additions={i for i,(name,stage,_) in enumerate(army.rows)
                   if not stage or (name,stage) not in roster or i in extras}
        originals=(set(range(len(army.rows)))-additions) | set(protected)
        _dismount_borrowed_crew(army,equipment,extras if state.get('native') else additions,originals)
    for rows in army.groups():
        has_equipment=any(refs(army.rows[i][2]) & equipment for i in rows)
        new=any(i in extras or not army.rows[i][1] or state['format']==4 and
                tuple(army.rows[i][:2]) not in roster for i in rows)
        possible={owners[i] for i in rows if owners[i] is not None}
        owner=next(iter(possible)) if len(possible)==1 and not set(rows).intersection(uncertain) else None
        if owner is None and (has_equipment or new):
            # In real saves one captured gun can link several original
            # squads. Never silently give marked allies to the host.
            if not set(rows).intersection(protected):
                owner=0
            new=True
        if new and reserve is not None:
            reserve.update(rows)
        for i in rows:
            owners[i]=owner
    return owners


def review_groups(army,resolved):
    unknown=[i for i,owner in enumerate(resolved) if owner is None]
    return [[i for i in row if i in unknown] for row in army.groups() if any(i in unknown for i in row)]


def short(value):
    return format(value.normalize(),'f') if value else '0'


def roster_stats(army):
    """Snapshot surviving personnel and equipment, excluding support call-ins.

    GOH saves Score on both humans and vehicles. Only soldier scores belong
    in personnel XP. Missing ranks may come from a mod's breed defaults.
    """
    support={u for _,stage,ids in army.rows if stage==6 for u in refs(ids)}
    soldiers=equipment=0
    ranks=Counter()
    xp=Decimal(0)
    for part in army.parts:
        if not part.startswith(('{Human ','{Entity ')):
            continue
        data=QUOTED.sub('',part)
        if HEX.search(data)[0] in support:
            continue
        if part.startswith('{Entity '):
            equipment+=1
            continue
        soldiers+=1
        level=re.search(r'\{Veterancy\s+(\d{1,6})\s*\}',data)
        score=re.search(r'\{Score\s+(\d+(?:\.\d+)?)\s*\}',data)
        if level and int(level[1]):
            ranks[level[1]]+=1
        if score:
            xp+=Decimal(score[1])
    return dict(soldiers=soldiers,equipment=equipment,ranks=dict(ranks),xp=short(xp))


@dataclass(frozen=True)
class Report:
    number:int
    gains:dict
    changes:tuple
    survivors:int
    before:dict | None=None
    after:dict | None=None
    captures:tuple=()


def report(before_info,before_rows,after,baseline=None,*,resources=RESOURCES):
    if isinstance(before_rows,Army):
        baseline=roster_stats(before_rows)
        before_rows=before_rows.rows
    gains={key:short(Decimal(after.info[key])-Decimal(before_info[key])) for key in resources}
    def strength(rows):
        squads,units,reserves=Counter(),Counter(),Counter()
        for name,stage,ids in rows:
            squads[name]+=1
            units[name]+=len(refs(ids))
            if not stage:
                reserves[name]+=1
        return squads,units,reserves
    old,old_units,old_reserve=strength(before_rows)
    new,new_units,new_reserve=strength(after.army.rows)
    # Each player's existing reserves are carried over verbatim. Count only
    # extra equipment in this personal save, never the entire combined army.
    equipment=after.army.equipment()
    flags={HEX.search(p)[0] for p in after.army.parts
           if p.startswith('{Entity ') and '{CapturedByUser}' in QUOTED.sub('',p)}
    captured=Counter(name for name,stage,ids in after.army.rows
                     if not stage and refs(ids) & equipment)
    confirmed=Counter(name for name,stage,ids in after.army.rows if not stage and refs(ids) & flags)
    # A surviving vehicle moved to reserve isn't loot. An explicit game
    # marker also covers a capture replacing a loss of the same model.
    captured=((captured-old_reserve) & (new-old)) | (confirmed-old_reserve)
    changes=[]
    for name in sorted(old.keys()|new.keys()):
        count=new[name]-old[name]
        added=new_reserve[name]-old_reserve[name]
        if count>0:
            changes.append((name,f'+{count} in reserve' if added==count else f'+{count} squads'))
        elif count<0:
            changes.append((name,f'{-count} lost'))
        elif added>0:
            changes.append((name,f'+{added} in reserve, total unchanged'))
        if old[name] and new[name] and old_units[name]!=new_units[name]:
            changes.append((name,f'{old_units[name]} → {new_units[name]} members'))
    return Report(int(after.info['playedGames']),gains,tuple(changes),sum(new_units.values()),
                  baseline,roster_stats(after.army),tuple(sorted(captured.items())))


def host_rows(meta):
    rows=[tuple(row[:3]) for row in meta['roster'] if row[3]==0]
    rows.extend(Army(meta['players'][0]['reserve']).rows)
    return rows


def host_report(meta,after):
    player=meta['players'][0]
    if meta['format']<4:
        # Older manifests may lack a per-owner roster or a personal balance.
        # Do not invent losses or let a missing report prevent a return.
        return None
    return report(player['personal'],host_rows(meta),after,player.get('roster_stats'),
                  resources=meta.get('battle_start',RESOURCES))
