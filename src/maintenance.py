"""Explicit Conquest maintenance rules and edits to saved overrides only."""
from collections import Counter
from contextlib import ExitStack
from decimal import Decimal, ROUND_DOWN
from zipfile import ZipFile
import re
import posixpath

from conquest import DEAD, blocks, check, refs
from unit_pricing import _end
from weapon_fill import weapon_targets
from vehicle_fuel import fuel_capacity, refuel
from item_sizes import inventory_stats

NUM = r'(?:\d+(?:\.\d*)?|\.\d+)'
ENTITY = re.compile(r'\{(Human|Entity) "([^"]+)" (0x[\da-fA-F]+)\b')
INVENTORY = re.compile(r'\{Inventory (0x[\da-fA-F]+)\b')
ITEM = re.compile(r'\{item\s+((?:"[^"]+"\s+)*"[^"]+")(?:\s+(\d+)\b)?')
CELL = re.compile(r'\s+\{cell (\d+) (\d+)\}\s*\}')
MOUNTED = re.compile(r'\s+filling (?:"[^"]+"\s+)+\d+\s+\{cell (\d+) (\d+)\}\s*\{user "[^"]+"\}\s*\}')
BROKEN = re.compile(r'\{Component "([\w.-]+)"\s+\{State broken\}'
                    r'(?:\s+\{RepairTimeLeft '+NUM+r'\})?\s+\{Health 0(?:\.0+)?\}'
                    r'(?:\s+\{HealthBroken '+NUM+r'\})?\s*\}')
WORN = re.compile(r'\{Component "([\w.-]+)"\s+\{Health ('+NUM+r')\}'
                  r'(?:\s+\{HealthBroken '+NUM+r'\})?\s*\}')


def _fields(data):
    out={}
    for child in blocks('{root '+data+'}', 'root'):
        m=re.match(r'\{\s*([^\s{}]+)',child)
        if m:
            out[m[1].lower()]=child[m.end():-1].strip()
    return out


def vehicle_rates(data):
    settings=_fields(data)
    if len(settings)==1 and 'resupplycost' not in settings:
        settings=_fields(next(iter(settings.values())))
    vehicle=_fields(_fields(settings.get('resupplycost','')).get('vehicles',''))
    weight=re.fullmatch('('+NUM+r')\s+AP',vehicle.get('weight',''),re.I)
    fuel=re.fullmatch('('+NUM+r')\s+AP',vehicle.get('fuel',''),re.I)
    repairs={}
    for key,value in _fields(vehicle.get('brokencomponent','')).items():
        pair=re.fullmatch('('+NUM+r')\s*%\s*MP\s+('+NUM+r')\s*%\s*AP',value,re.I)
        # Preserve unsupported entries so they cannot fall through to "other".
        repairs[key]=list(pair.groups()) if pair else None
    return dict(vehicle_ammo_rate=weight[1] if weight else None,fuel_rate=fuel[1] if fuel else None,repairs=repairs)


def _attributes(vfs,key,seen=()):
    if key in seen or len(seen)>10 or key not in vfs.files:
        return {}
    data=re.sub(r';[^\r\n]*','',vfs.read(key).decode('latin1'))
    parent=re.match(r'\s*\{from\s+"pattern ([\w-]+)"',data,re.I)
    values={}
    if parent:
        path=key.rsplit('/',1)[0]+'/'+parent[1].lower()+'.pattern'
        values=_attributes(vfs,path,seen+(key,))
    for inventory in re.findall(r'\{inventory\s+((?:[^{}]|\{[^{}]*\})*)\}',data,re.I):
        for name,val in re.findall(r'\{(weight|block|size)\s+([^{}]*)\}',inventory,re.I):
            values[name.lower()]=val.strip()
    return values


def _inventory(data):
    # Mounted weapons may sit beside the box and carry nested fields inside
    # it. Only direct box entries describe the vehicle's reserve inventory.
    matches=list(re.finditer(r'\{\s*extender\s+"inventory"',data,re.I))
    if len(matches)!=1:
        return []
    start=matches[0].end()
    try:
        body=data[start:_end(data,start,'{')-1]
        boxes=[part[m.end():-1] for part in blocks('{root '+body+'}','root')
               if (m:=re.match(r'\{\s*box\b',part,re.I))]
        if len(boxes)==1:
            return list(blocks('{root '+boxes[0]+'}','root'))
    except ValueError:
        # A malformed mod definition must not prevent other units loading.
        pass
    return []


def _dimensions(text):
    if re.fullmatch(r'[1-9]\d?\s+[1-9]\d?',text):
        return list(map(int,text.split()))


def _box_size(inventory):
    sizes=[m[1] for entry in inventory if (m:=re.fullmatch(r'\{\s*size\s+([^{}]+)\}',entry,re.I))]
    if len(sizes)==1:
        return _dimensions(sizes[0].strip())


def _loadout(inventory,weights):
    result={}
    for entry in inventory:
        m=re.fullmatch(r'\{\s*item\s+"([^"]+)"\s+(\d+)\s*\}',entry,re.I)
        if not m:
            continue
        name,count=m.groups()
        tokens=name.lower().split()
        if tokens[:1]==['ammo']:
            tokens=tokens[1:]
        if tokens[-1:]!=['ammo']:
            tokens.append('ammo')
        key=' '.join(tokens)
        if key in weights and int(count)>0:
            result[key]=[int(count),weights[key]] if key not in result else None
    return {k:v for k,v in result.items() if v}


def _box_defaults(vfs,properties,src,cache,path='',chain=()):
    """Resolve inherited box dimensions and initial stores in include order."""
    inventory=[]
    for ref in re.findall(r'\(\s*include\s+"([^"]+\.ext)"\s*\)',src,re.I):
        key=posixpath.normpath(posixpath.join(posixpath.dirname(path),ref.lower().replace('\\','/'))).lstrip('/')
        if not key.startswith('properties/') or key in chain or len(chain)>=12:
            continue
        if key not in cache:
            data=vfs.read(key) if key in vfs.files else (
                properties.read(key) if properties and key in properties.NameToInfo else b'')
            text=re.sub(r';[^\r\n]*','',data.decode('latin1'))
            cache[key]=_box_defaults(vfs,properties,text,cache,key,chain+(key,))
        inventory.extend(cache[key])
    local=_inventory(src)
    if any(re.fullmatch(r'\{\s*clear\s*\}',item,re.I) for item in local):
        inventory=[item for item in inventory if not re.match(r'\{\s*item\b',item,re.I)]
    if any(re.match(r'\{\s*size\b',item,re.I) for item in local):
        inventory=[item for item in inventory if not re.match(r'\{\s*size\b',item,re.I)]
    return inventory+local


def _stores(inventory,stats):
    """Only explicitly issued, priced items; never make new filled weapons from a name."""
    targets={}
    for item in inventory:
        match=re.fullmatch(r'\{\s*item\s+"([^"]+)"\s+(\d+)\s*\}',item,re.I)
        if not match:
            continue
        key=match[1].lower()
        weight=stats.get(key,{}).get('weight')
        if weight and Decimal(weight)>0 and int(match[2])>0:
            targets[key]=[int(match[2]),weight] if key not in targets else None
    return {k:v for k,v in targets.items() if v}


def maintenance_catalog(vfs,table,rules,data,names):
    from human_supplies import human_catalog
    from vehicle_supplies import SupplyCatalog
    rules.update(vehicle_rates(data))
    ammo={}
    weights={}
    sizes={}
    for key in vfs.files:
        if not key.endswith('.ammo'):
            continue
        name=key.rsplit('/',1)[-1].replace('.',' ')
        attrs=_attributes(vfs,key)
        weight=attrs.get('weight','')
        if name in weights or not re.fullmatch(NUM,weight) or Decimal(weight)<=0:
            weights[name]=None
            ammo.pop(name,None)
            continue
        weights[name]=weight
        if size:=_dimensions(attrs.get('size','')):
            sizes[name]=size
        block=attrs.get('block','')
        if block.isdigit() and int(block)>0:
            ammo[name]=[int(block),weight]
    weights={k:v for k,v in weights.items() if v}
    stats=inventory_stats(vfs)
    rules['human_supplies']=human_catalog(vfs,data,weights,stats,ammo)
    rules['chassis_mp']={name:str(row[0]) for name,row in table.chassis.items()
                         if name in names and row and row[0]>0}
    # Base vehicle definitions live outside gamelogic.pak. Resolve mod
    # overrides by entity ID, rejecting ambiguous definitions in one layer.
    loadouts=rules['vehicle_ammo']={}
    weapons=rules['vehicle_weapons']={}
    boxes=rules['vehicle_boxes']={}
    stores=rules['vehicle_stores']={}
    fuel=rules['vehicle_fuel']={}
    sources={}
    def add(path,layer,entry):
        if path.endswith('.def'):
            name=path.rsplit('/',1)[-1][:-4]
            if name in names:
                sources.setdefault(name,{}).setdefault(layer,[]).append(entry)
    for key in vfs.files:
        if key.removeprefix('entity/').startswith('-vehicle/'):
            add(key,vfs.files[key][0],key)
    layers=getattr(vfs,'layers',[])
    pack=layers[0]/'entity/-vehicle.pak' if layers else None
    inherited={}
    with ExitStack() as stack:
        archive=properties=None
        if pack and pack.is_file():
            archive=stack.enter_context(ZipFile(pack))
            for entry in archive.namelist():
                add(entry.lower(),0,entry)
        if layers and (layers[0]/'properties.pak').is_file():
            properties=stack.enter_context(ZipFile(layers[0]/'properties.pak'))
        meters=SupplyCatalog(vfs,properties,rules,data)
        for name,choices in sources.items():
            layer=max(choices)
            if len(choices[layer])==1:
                entry=choices[layer][0]
                raw=vfs.read(entry) if layer else archive.read(entry)
                src=re.sub(r';[^\r\n]*','',raw.decode('latin1'))
                meters.add_vehicle(name,src)
                if litres:=fuel_capacity(vfs,src,entry,archive):
                    fuel[name]=litres
                if targets:=weapon_targets(vfs,src,weights):
                    weapons[name]=targets
                inventory=_box_defaults(vfs,properties,src,inherited)
                loadout=_loadout(inventory,weights)
                if loadout:
                    loadouts[name]=loadout
                if equipment:=_stores(inventory,stats):
                    stores[name]=equipment
                if (loadout or equipment) and (size:=_box_size(inventory)):
                    boxes[name]=size
    rules['ammo_sizes']={**{k:v['size'] for k,v in stats.items() if 'size' in v},
                         **{key:size for key,size in sizes.items() if key in weights}}
    return ammo


def _selected(army,indices):
    ids=set()
    for i in indices:
        _,stage,raw=army.rows[i]
        if stage!=6:
            ids.update(refs(raw))
    return ids


def _positive(value,reason):
    check(re.fullmatch(NUM,str(value)) and Decimal(value)>0,reason)
    return Decimal(value)


def replacement_price(army,ids,slots,lost,vehicles):
    # Captured guns keep their original squad key, even after receiving a
    # different faction's crew. Don't create foreign soldiers from that key.
    expected=dict(vehicles)
    survivors={m[3]:(m,part) for part in army.parts if (m:=ENTITY.match(part))}
    for index,member in enumerate(ids):
        if member==DEAD:
            continue
        check(member in survivors,'Cannot identify surviving squad member.')
        m,part=survivors[member]
        if index in expected:
            check('{CapturedByUser}' not in part,'No reliable replacement roster for captured equipment.')
            kind,breed='Entity',expected[index]
        else:
            kind,breed='Human',slots[index][0]
        check(m[1]==kind and m[2].lower()==breed.lower(),'Squad composition has changed. Cannot identify casualties.')
    return sum(_positive(slots[i][1],'No reliable MP price for replacement crew.') for i in lost)


def _children(text,root,edit):
    # Walk direct children without normalizing whitespace or touching nested
    # weapon, armor or attachment records that happen to use the same names.
    pos=0
    output=[]
    for child in blocks(text,root):
        start=text.index(child,pos)
        output.extend((text[pos:start],edit(child)))
        pos=start+len(child)
    return ''.join(output)+text[pos:]


def _empty_slots(box,targets,size,sizes,buy):
    """Locate missing stacks only in an explicit override with known geometry."""
    if not size:
        return
    width,height=size
    occupied=set()
    unknown=set()
    present=set()
    items=iter(blocks(box,'box'))
    if next(items,None)!='{clear}':
        return
    def cells(x,y,w,h):
        return {(a,b) for a in range(x,x+w) for b in range(y,y+h)}
    for item in items:
        m=ITEM.match(item)
        if not m or not (cell:=CELL.fullmatch(item,m.end()) or MOUNTED.fullmatch(item,m.end())):
            return
        key=' '.join(re.findall(r'"([^"]+)"',m[1])).lower()
        present.add(key)
        x,y=map(int,cell.groups())
        if x>=width or y>=height:
            return
        if key not in sizes:
            unknown.add((x,y))
            continue
        w,h=sizes[key]
        area=cells(x,y,w,h)
        if x+w>width or y+h>height or occupied & area:
            return
        occupied.update(area)
    # An unknown rectangular item cannot extend through an occupied cell
    # on its starting row or column. Leave all other possible cells reserved.
    if occupied & unknown:
        return
    obstacles=occupied|unknown
    for x,y in unknown:
        right=min((a for a,b in obstacles if b==y and a>x),default=width)
        bottom=min((b for a,b in obstacles if a==x and b>y),default=height)
        occupied.update(cells(x,y,right-x,bottom-y))
    for key in targets:
        if key in present or key not in sizes or not re.fullmatch(r'[\w.-]+(?: [\w.-]+)*',key):
            continue
        w,h=sizes[key]
        place=next(((x,y) for y in range(height-h+1) for x in range(width-w+1)
                    if occupied.isdisjoint(cells(x,y,w,h))),None)
        if place and (count:=buy(*targets[key])):
            occupied.update(cells(*place,w,h))
            yield key,place,count


def _budget(value):
    limit=Decimal(value)
    check(limit.is_finite() and limit>=0,'Invalid maintenance budget.')
    return limit


def _reload(part,owner,stations,buy):
    """Only explicit low magazine counts require rounds beyond the reserve box."""
    def magazine(child):
        m=re.match(r'\{State\b(?:\s+"([^"]+)")?',child)
        target=stations.get((m[1] or '').lower()) if m else None
        if not target:
            return child
        weapon,ammo,capacity,weight=target
        fields=list(blocks(child,m[0][1:]))
        counts=[f for f in fields if f.startswith('{Bullets ')]
        if len(counts)!=1 or not (count:=re.fullmatch(r'\{Bullets (\d+)\}',counts[0])):
            return child
        for field in fields:
            if not field.startswith('{Weapon '):
                continue
            # Preserve alternate rounds and captured replacement weapons.
            override=re.fullmatch(r'\{Weapon "([^"]+)" filling ((?:"[^"]+"\s*)+)\}',field)
            if not override or override[1].lower()!=weapon or ' '.join(
                    re.findall(r'"([^"]+)"',override[2])).lower()!=ammo:
                return child
        current=int(count[1])
        if current>=capacity or not (added:=buy(capacity-current,weight)):
            return child
        return _children(child,m[0][1:],lambda f:'{Bullets %d}'%(current+added) if f==counts[0] else f)
    return _children(part,owner[0][1:],lambda field:
                     _children(field,'Weaponry',magazine) if field.startswith('{Weaponry') else field)


def resupply(army,indices,rules,ammo,*,allow_empty=False,budget=None):
    """Service explicit stores and meters, spending at most the available AP."""
    from human_supplies import refill_human
    from vehicle_supplies import refill_meters
    if budget is not None:
        budget=_budget(budget)
    ids=_selected(army,indices)
    owners={m[3]:m for p in army.parts if (m:=ENTITY.match(p)) and m[3] in ids}
    cost=Decimal(0)
    parts=army.parts.copy()
    inventories=Counter(m[1] for p in parts if (m:=INVENTORY.match(p)))
    seen=set()
    for i,part in enumerate(parts):
        inv=INVENTORY.match(part)
        if inv:
            owner=owners.get(inv[1])
        elif '{Bullets ' in part and (entity:=ENTITY.match(part)):
            owner=owners.get(entity[3])
        else:
            continue
        if not owner:
            continue
        human=owner[1]=='Human'
        rate=rules.get('ammo_rate' if human else 'vehicle_ammo_rate')
        def buy(missing,weight):
            nonlocal cost
            price=_positive(weight,'Unsupported ammo weight.')*_positive(rate,'Unsupported ammo cost rule.')/1000
            if budget is not None and missing*price>budget-cost:
                missing=int((budget-cost)//price)
            cost+=missing*price
            return missing
        if not inv:
            if not human and (stations:=rules.get('vehicle_weapons',{}).get(owner[2].lower())):
                parts[i]=_reload(part,owner,stations,buy)
            continue
        vehicle=owner[2].lower()
        if human and inventories[inv[1]]==1 and rules.get('human_supplies'):
            refill_result=refill_human(part,vehicle,rules,None if budget is None else budget-cost)
            if refill_result is not None:
                parts[i],spent=refill_result
                cost+=spent
                continue
        targets=ammo if human else {**rules.get('vehicle_ammo',{}).get(vehicle,{}),
                                    **rules.get('vehicle_stores',{}).get(vehicle,{})}
        if not targets:
            continue
        def refill(item):
            m=ITEM.match(item)
            if not m:
                return item
            name=' '.join(re.findall(r'"([^"]+)"',m[1])).lower()
            if name not in targets:
                return item
            if not human:
                key=(inv[1],name)
                check(key not in seen,'Cannot safely refill split vehicle ammo stacks.')
                seen.add(key)
            if not CELL.fullmatch(item,m.end()):
                return item
            count,weight=targets[name]
            # GoH omits the amount for a single round. Only a plain cell
            # record can be extended, never a weapon or custom attachment.
            current=int(m[2] or 1)
            if current>=count or not (added:=buy(count-current,weight)):
                return item
            count=current+added
            if m[2] is None:
                return item[:m.end()]+' '+str(count)+item[m.end():]
            return item[:m.start(2)]+str(count)+item[m.end(2):]
        def box(child):
            if not re.match(r'\{box\b',child):
                return child
            filled=_children(child,'box',refill)
            if human or inventories[inv[1]]!=1 or part[len(inv[0]):-1].strip()!=child:
                return filled
            size=rules.get('vehicle_boxes',{}).get(vehicle)
            for key,(x,y),count in _empty_slots(child,targets,size,rules.get('ammo_sizes',{}),buy):
                tokens=' '.join('"'+word+'"' for word in key.split())
                filled=filled[:-1]+'{item %s %d {cell %d %d}}}'%(tokens,count,x,y)
            return filled
        parts[i]=_children(part,inv[0][1:],box)
    if rules.get('fuel_rate'):
        price=Decimal(rules['fuel_rate'])
        def buy_fuel(missing):
            nonlocal cost
            amount=missing
            if budget is not None and price*amount>budget-cost:
                amount=((budget-cost)/price).quantize(Decimal('0.0001'),rounding=ROUND_DOWN)
            cost+=price*amount
            return amount
        for i,part in enumerate(parts):
            if '{FuelBag' in part and (owner:=ENTITY.match(part)) and owner[3] in ids:
                target=rules.get('vehicle_fuel',{}).get(owner[2].lower())
                if target:
                    parts[i]=refuel(part,owner,target,buy_fuel)
    meter_cost,parts=refill_meters(parts,ids,rules,budget=None if budget is None else budget-cost)
    cost+=meter_cost
    check(budget is None or cost<=budget,'Supply cost exceeds available AP.')
    check(allow_empty or parts!=army.parts,'No ammunition or supplies need topping up.')
    return cost,parts


_REPAIR_AI={'reversing_to_repair','selected_tank_to_repair','mace_repair_return','ai_stopping_to_repair'}
_DAMAGE_FLAG=re.compile(r'(?:broken|damaged)_(.+)|(.+?)_(?:broken|break|brake|damaged)')
_DRIVE=('body','engine','transmission','track','wheel','chassis')


def _damage_target(tag):
    """Both GEM and mods synthesize tag names from the component identifier."""
    if tag=='turret_stopped_by_body':
        return 'body'
    if re.fullmatch(r'engine_damage_(?:auto\d+|ptr\d+|shell\d+|shell_global|death)',tag):
        return 'engine'
    if re.fullmatch(r'major_broken\d*',tag):
        return '*'
    if match:=_DAMAGE_FLAG.fullmatch(tag):
        name=(match[1] or match[2]).removesuffix('_component')
        return {'hull':'body','wheels':'wheel','tracks':'track','one_ammo':'ammo',
                'trackl':'trackleft','trackr':'trackright'}.get(name,name)


def _blocked(name,down):
    if name=='*':
        return bool(down)
    # A shared wheel, track or gun flag still applies if a sibling is down.
    return any(k==name or k.startswith(name+'_') or
               name in ('track','wheel','gun','turret','shield','ammo') and k.startswith(name)
               or re.fullmatch(re.escape(k)+r'\d+',name) for k in down)


def _restore_vehicle(part,owner,tags,fixed):
    """Remove only effects of repaired parts. Scripts can re-break a restored chassis."""
    down=set()
    for field in blocks(part,owner[0][1:]):
        component=re.match(r'\{Component "([^"]+)"',field)
        if component and ('{State ' in field or re.search(r'\{Health 0(?:\.0+)?\}',field)):
            down.add(component[1].lower())
    cleared={tag:key for tag in tags if (key:=_damage_target(tag)) and not _blocked(key,down)}
    release=set(cleared)
    hull=('body' in fixed or 'body' in cleared.values()) and not _blocked('body',down)
    if hull:
        release.update({'deactivated','death_counter_start'})
        release.update(t for t in tags if re.fullmatch('death_counter_[0-9]+',t))
    if not down and (hull or release or fixed):
        release.update(_REPAIR_AI)
    drive=(not any(k.startswith(_DRIVE) for k in down) and
           (not down or any(k.startswith(_DRIVE) for k in fixed.union(cleared.values()))))

    def edit(field):
        if drive and re.match(r'\{Chassis\b',field):
            field=_children(field,'Chassis',lambda f:'' if f=='{Broken}' else f)
            return '' if re.fullmatch(r'\{Chassis\s*\}',field) else field
        if hull and field=='{Able "-select"}':
            return ''
        if hull and re.match(r'\{Placer\b',field):
            # Folded artillery uses disabled driver1/seat1 positions too.
            field=_children(field,'Placer',lambda f:'' if re.fullmatch(
                r'\{State "(?:driver|gunner|commander|loader)"\s+\{Disable\}\s*\}',f) else f)
            return '' if re.fullmatch(r'\{Placer\s*\}',field) else field
        if fixed and re.match(r'\{Armor\b',field) and '{wounds' in field:
            def wounds(group):
                if not re.match(r'\{wounds\b',group):
                    return group
                def undamaged(hit):
                    m=re.match(r'\{damage "([^"]+)"',hit)
                    return '' if m and m[1].lower() in fixed else hit
                group=_children(group,'wounds',undamaged)
                return '' if re.fullmatch(r'\{wounds\s*\}',group) else group
            field=_children(field,'Armor',wounds)
            return '' if re.fullmatch(r'\{Armor\s*\}',field) else field
        return field
    return _children(part,owner[0][1:],edit),release


def finish_repairs(parts,repaired=None):
    """Reconcile locks on an edited copy, including earlier builds' paid repairs on export."""
    tags={}
    for part in parts:
        if part.startswith('{Tags ') and len(ids:=refs(part))==1:
            tags.setdefault(next(iter(ids)),set()).update(t.lower() for t in re.findall(r'"([^"]+)"',part))
    releases={}
    for i,part in enumerate(parts):
        owner=ENTITY.match(part)
        if not owner or owner[1]!='Entity':
            continue
        uid=owner[3]
        names=tags.get(uid,set())
        if repaired is not None:
            if uid not in repaired:
                continue
        elif '{Broken}' not in part and not any(map(_damage_target,names)):
            continue
        parts[i],releases[uid]=_restore_vehicle(part,owner,names,repaired[uid] if repaired is not None else set())
    result=[]
    for part in parts:
        if part.startswith('{Tags ') and len(ids:=refs(part))==1 and (released:=releases.get(next(iter(ids)))):
            part=re.sub(r'\s+"([^"]+)"',lambda m:'' if m[1].lower() in released else m[0],part)
            if '"' not in part:
                continue
        result.append(part)
    return result


def repair_parts(army,indices,rules,*,allow_empty=False,budgets=None):
    """Repair each whole component affordable with the remaining (MP, AP)."""
    if budgets is not None:
        available_mp,available_ap=map(_budget,budgets)
    ids=_selected(army,indices)
    parts=army.parts.copy()
    mp=ap=Decimal(0)
    rates=rules.get('repairs',{})
    repaired={}
    for i,part in enumerate(parts):
        owner=ENTITY.match(part)
        if not owner or owner[1]!='Entity' or owner[3] not in ids or '{Component ' not in part:
            continue
        seen=set()
        fixed=set()
        def repair(child):
            nonlocal mp,ap
            if not child.startswith('{Component '):
                return child
            if '{State broken}' not in child:
                # The campaign only prices broken components. A positive
                # health override is wear; the mounted model supplies full HP.
                worn=WORN.fullmatch(child)
                if worn and Decimal(worn[2])>0:
                    fixed.add(worn[1].lower())
                    return ''
                return child
            m=BROKEN.fullmatch(child)
            check(m,'Unsupported broken component record.')
            name=m[1].lower()
            check(name not in seen,'Duplicate broken component.')
            seen.add(name)
            group=re.fullmatch(r'(track|shield|turret)(?:left|right|l|r|_lower)?\d*',name)
            category=group[1] if group else name
            pair=rates.get(name,rates.get(category,rates.get('other')))
            check(pair,'Unsupported repair price for '+name+'.')
            base=_positive(rules.get('chassis_mp',{}).get(owner[2].lower()),'No chassis MP price for '+owner[2]+'.')
            price_mp=base*Decimal(pair[0])/100
            price_ap=base*Decimal(pair[1])/100
            if budgets is not None and (mp+price_mp>available_mp or ap+price_ap>available_ap):
                return child
            mp+=price_mp
            ap+=price_ap
            fixed.add(name)
            return ''
        parts[i]=_children(part,owner[0][1:],repair)
        if fixed:
            repaired[owner[3]]=fixed
    if repaired:
        parts=finish_repairs(parts,repaired)
    check(allow_empty or repaired,'No supported damaged vehicle components found.')
    return (mp,ap),parts
