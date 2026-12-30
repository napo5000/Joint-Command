"""Explicit Conquest maintenance rules and edits to saved overrides only."""
from decimal import Decimal
from zipfile import ZipFile
import re

from conquest import DEAD, blocks, check, refs

NUM = r'(?:\d+(?:\.\d*)?|\.\d+)'
ENTITY = re.compile(r'\{(Human|Entity) "([^"]+)" (0x[\da-fA-F]+)\b')
ITEM = re.compile(r'\{item ((?:"[^"]+"\s+)+)(\d+)\b')
CELL = re.compile(r'\s+\{cell \d+ \d+\}\s*\}')
BROKEN = re.compile(r'\{Component "(\w+)"\s+\{State broken\}'
                    r'(?:\s+\{RepairTimeLeft '+NUM+r'\})?\s+\{Health 0(?:\.0+)?\}'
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
    repairs={}
    for key,value in _fields(vehicle.get('brokencomponent','')).items():
        pair=re.fullmatch('('+NUM+r')\s*%\s*MP\s+('+NUM+r')\s*%\s*AP',value,re.I)
        # Preserve unsupported entries so they cannot fall through to "other".
        repairs[key]=list(pair.groups()) if pair else None
    return dict(vehicle_ammo_rate=weight[1] if weight else None,repairs=repairs)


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
        for name,val in re.findall(r'\{(weight|block)\s+([^{}]*)\}',inventory,re.I):
            values[name.lower()]=val.strip()
    return values


def _loadout(data,weights):
    data=re.sub(r';[^\r\n]*','',data)
    matches=re.findall(r'\{extender\s+"inventory"\s+\{box\s+((?:[^{}]|\{[^{}]*\})*)\}\s*\}',data,re.I)
    if len(matches)!=1:
        return {}
    result={}
    for name,count in re.findall(r'\{item\s+"([^"]+)"\s+(\d+)\s*\}',matches[0],re.I):
        tokens=name.lower().split()
        if tokens[:1]==['ammo']:
            tokens=tokens[1:]
        if tokens[-1:]!=['ammo']:
            tokens.append('ammo')
        key=' '.join(tokens)
        if key in weights and int(count)>0:
            result[key]=[int(count),weights[key]] if key not in result else None
    return {k:v for k,v in result.items() if v}


def maintenance_catalog(vfs,table,rules,data,names):
    rules.update(vehicle_rates(data))
    ammo={}
    weights={}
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
        block=attrs.get('block','')
        if block.isdigit() and int(block)>0:
            ammo[name]=[int(block),weight]
    weights={k:v for k,v in weights.items() if v}
    rules['chassis_mp']={name:str(row[0]) for name,row in table.chassis.items()
                         if name in names and row and row[0]>0}
    # Base vehicle definitions live outside gamelogic.pak. Resolve mod
    # overrides by entity ID, rejecting ambiguous definitions in one layer.
    loadouts=rules['vehicle_ammo']={}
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
    def resolve(archive):
        for name,choices in sources.items():
            layer=max(choices)
            if len(choices[layer])==1:
                entry=choices[layer][0]
                raw=vfs.read(entry) if layer else archive.read(entry)
                loadout=_loadout(raw.decode('latin1'),weights)
                if loadout:
                    loadouts[name]=loadout
    if pack and pack.is_file():
        with ZipFile(pack) as archive:
            for entry in archive.namelist():
                add(entry.lower(),0,entry)
            resolve(archive)
    else:
        resolve(None)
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


def resupply(army,indices,rules,ammo):
    ids=_selected(army,indices)
    owners={m[3]:m for p in army.parts if (m:=ENTITY.match(p)) and m[3] in ids}
    cost=Decimal(0)
    parts=army.parts.copy()
    seen=set()
    for i,part in enumerate(parts):
        inv=re.match(r'\{Inventory (0x[\da-fA-F]+)\b',part)
        if not inv or inv[1] not in owners:
            continue
        owner=owners[inv[1]]
        human=owner[1]=='Human'
        targets=ammo if human else rules.get('vehicle_ammo',{}).get(owner[2].lower(),{})
        if not targets:
            continue
        rate=rules.get('ammo_rate' if human else 'vehicle_ammo_rate')
        def refill(item):
            nonlocal cost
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
            missing=count-int(m[2])
            if missing<=0:
                return item
            cost+=missing*Decimal(weight)*_positive(rate,'Unsupported ammo cost rule.')/1000
            return item[:m.start(2)]+str(count)+item[m.end(2):]
        def box(child):
            return _children(child,'box',refill) if re.match(r'\{box\b',child) else child
        parts[i]=_children(part,inv[0][1:],box)
    check(cost>0,'No supported partial infantry or vehicle ammo stacks found.')
    return cost,parts


def repair_parts(army,indices,rules):
    ids=_selected(army,indices)
    parts=army.parts.copy()
    mp=ap=Decimal(0)
    rates=rules.get('repairs',{})
    for i,part in enumerate(parts):
        owner=ENTITY.match(part)
        if not owner or owner[1]!='Entity' or owner[3] not in ids or '{State broken}' not in part:
            continue
        seen=set()
        def repair(child):
            nonlocal mp,ap
            if not child.startswith('{Component ') or '{State broken}' not in child:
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
            mp+=base*Decimal(pair[0])/100
            ap+=base*Decimal(pair[1])/100
            return ''
        parts[i]=_children(part,owner[0][1:],repair)
    check(mp+ap>0,'No supported broken vehicle components found.')
    return (mp,ap),parts
