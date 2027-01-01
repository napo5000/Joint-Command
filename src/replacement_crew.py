"""Resolve casualties in a captured vehicle against its current commander's roster."""
from decimal import Decimal
import re

from conquest import DEAD, HEX, check
from maintenance import ENTITY, NUM, replacement_price


def _crew_map(builder):
    # Only a breed actually used in this faction's mounted vehicle definitions
    # can supply a replacement. Keep conflicting prices ambiguous.
    crew={}
    prefix='mp/'+builder.info['army'].casefold()+'/'
    for unit in builder.units.values():
        if unit.get('owned_only') or not unit.get('vehicles') or 'sp' in unit:
            continue
        for breed,price in zip(unit['crew'],unit['crew_cost'],strict=True):
            path=breed.casefold()
            if not path.startswith(prefix):
                continue
            role=path[len(prefix):]
            value=Decimal(str(price)) if re.fullmatch(NUM,str(price)) else None
            crew.setdefault(role,set()).add((breed,value))
    return crew


def _local_crew(crew,breed):
    # Prefer the same era and role. A different era is safe to select only
    # when the local roster has a single definition of that role.
    path=breed.casefold().split('/',2)
    if len(path)!=3 or path[0]!='mp':
        return None
    candidates=crew.get(path[2])
    if candidates is None:
        role=path[2].rsplit('/',1)[-1]
        candidates={pair for name,values in crew.items() if name.rsplit('/',1)[-1]==role
                    for pair in values}
        # Captured variants can suffix a role with a vehicle or weapon ID.
        # Use the longest locally priced base role in that era only.
        if not candidates:
            base=path[2]
            while '_' in base.rsplit('/',1)[-1]:
                base=base.rsplit('_',1)[0]
                if base in crew:
                    candidates=crew[base]
                    break
    if len(candidates)==1:
        name,price=next(iter(candidates))
        if price and price>0:
            return name,price


def _captured_slots(builder,spec,ids,slots,*,preview=False):
    if not spec['vehicles']:
        return None
    members={m[3]:(m,part) for part in builder.army.parts if (m:=ENTITY.match(part))}
    if not any(member in members and '{CapturedByUser}' in members[member][1]
               for member in ids if member!=DEAD):
        return None
    # Do not assume a captured transport in a mixed squad owns every seat.
    check(len(spec['vehicles'])==1,'Cannot identify crew for multiple captured vehicles.')
    pos,vehicle=spec['vehicles'][0]
    actual,part=members.get(ids[pos],(None,''))
    check(actual and actual[1]=='Entity' and actual[2].casefold()==vehicle.casefold()
          and '{CapturedByUser}' in part,'Cannot identify captured vehicle.')
    crew=_crew_map(builder)
    for i,member in enumerate(ids):
        if i==pos:
            continue
        if member!=DEAD:
            # A saved crew may include another faction's survivors. They keep
            # their original breed, inventory, experience and any seating links.
            human=members.get(member,(None,''))[0]
            check(human and human[1]=='Human','Cannot identify surviving crew member.')
            slots[i]=(human[2],None)
            continue
        local=_local_crew(crew,slots[i][0])
        if local:
            slots[i]=local
        elif not preview:
            raise ValueError('No matching crew and MP price for this captured vehicle in your faction.')
    return slots


def replacements(builder,spec,ids,slots,lost):
    captured=_captured_slots(builder,spec,ids,slots)
    if captured is not None:
        price=sum(captured[i][1] for i in lost)
    else:
        price=replacement_price(builder.army,ids,slots,lost,spec['vehicles'])
    return price,[('Human',slots[i][0]) for i in lost]


def crew_for_row(builder,index):
    """Show the same crew that reinforcing this roster row would produce."""
    key,_,raw=builder.army.rows[index]
    spec=builder.units.get(key)
    if not spec:
        return []
    if not spec.get('vehicles') or len(spec['crew'])!=len(spec.get('crew_cost',())):
        return spec['crew']
    ids=HEX.findall(raw)
    slots=list(zip(spec['crew'],spec['crew_cost'],strict=True))
    for position,_ in spec['vehicles']:
        slots.insert(position,None)
    if len(ids)==len(slots):
        try:
            if _captured_slots(builder,spec,ids,slots,preview=True):
                return [s[0] for s in slots if s]
        except ValueError:
            pass
    return spec['crew']
