"""Resolve a finished Conquest save and summarize the personal result."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re

from conquest import Army,MID,RESOURCES,refs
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
        ids=MID.findall(part)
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
    for name,wave,ids in army.rows:
        members=refs(ids)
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
                    uncertain.add(len(result))
                known.update(proof)
        else:
            known=({p for u in members for p in marked[u]} or
                   {controlled[u] for u in members if u in controlled})
        if not known and not vehicle and wave and returned[name,wave]<=original[name,wave]:
            known={owner for unit,stage,_,owner in roster if unit==name and stage==wave}
        if known and len(known)>1:
            uncertain.add(len(result))
        result.append(next(iter(known)) if known and len(known)==1 else None)
    return resolve_groups(state,army,result,reserve,uncertain)


def resolve_groups(state,army,owners,reserve=None,uncertain=()):
    """Unclaimed equipment belongs in host reserve, together with its crew."""
    equipment=army.equipment()
    roster={(r[0],r[1]) for r in state.get('roster',())}
    for rows in army.groups():
        has_equipment=any(refs(army.rows[i][2]) & equipment for i in rows)
        new=any(not army.rows[i][1] or state['format']==4 and
                tuple(army.rows[i][:2]) not in roster for i in rows)
        possible={owners[i] for i in rows if owners[i] is not None}
        owner=next(iter(possible)) if len(possible)==1 and not set(rows).intersection(uncertain) else None
        if owner is None and (has_equipment or new):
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


@dataclass(frozen=True)
class Report:
    number:int
    gains:dict
    changes:tuple
    survivors:int


def report(before_info,before_rows,after):
    gains={key:short(Decimal(after.info[key])-Decimal(before_info[key])) for key in RESOURCES}
    def strength(rows):
        squads,units=Counter(),Counter()
        for name,_,ids in rows:
            squads[name]+=1
            units[name]+=len(refs(ids))
        return squads,units
    old,old_units=strength(before_rows)
    new,new_units=strength(after.army.rows)
    changes=[]
    for name in sorted(old.keys()|new.keys()):
        count=new[name]-old[name]
        if count>0:
            changes.append((name,f'+{count} in reserve'))
        elif count<0:
            changes.append((name,f'{-count} lost'))
        elif old_units[name]!=new_units[name]:
            changes.append((name,f'{old_units[name]} → {new_units[name]} members'))
    return Report(int(after.info['playedGames']),gains,tuple(changes),sum(new_units.values()))


def host_report(meta,after):
    player=meta['players'][0]
    if meta['format']<4:
        # Older manifests may lack a per-owner roster or a personal balance.
        # Do not invent losses or let a missing report prevent a return.
        return None
    rows=[tuple(row[:3]) for row in meta['roster'] if row[3]==0]
    rows.extend(Army(player['reserve']).rows)
    return report(player['personal'],rows,after)
