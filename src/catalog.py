"""Read-only Conquest rules from the installed game and the save's ordered mod list."""
from pathlib import Path
from zipfile import ZipFile, is_zipfile
from decimal import Decimal
import hashlib
import json
import re
import zlib
from conquest import check

BASE = 'set/multiplayer/units/conquest/'
DC = 'set/dynamic_campaign/'
TIERS = ('low','standard','high','very_high')


def mod_dirs(root, raw):
    workshop = root.parents[1]/'workshop/content/400750'
    for name in re.findall(r'"([^"]+)"', raw or ''):
        name = name.partition(':')[0]
        check(name not in ('.','..') and not re.search(r'[\\/<>|?*]',name), 'Invalid mod name')
        match = re.fullmatch(r'mod_(\d+)',name,re.I)
        folder = workshop/match[1] if match else root/'mods'/name
        check((folder/'resource').is_dir(), 'Missing active mod '+name+'. Install the same mods as the host.')
        yield folder/'resource'


class Resources:
    def __init__(self, root, mods, *, menu=None):
        self.mods=mods
        self.files = {}
        self.archives = {}
        self.layers = [root/'resource',*mod_dirs(root,mods)]
        # Save browsing only needs the roots for Skin. Campaign setup uses
        # game rules and mod art, but never base-game unit portraits.
        if menu=='load':
            self.conquest_sets=[]
            return
        try:
            for index,folder in enumerate(self.layers):
                if index:
                    packages=sorted(folder.rglob('*.pak'))
                else:
                    packages=[folder/'gamelogic.pak']
                    if menu!='create':
                        packages.append(folder/'interface/scene.pak')
                for path in packages:
                    if not path.is_file() or not is_zipfile(path):
                        continue
                    # Both base packs are read again during catalog construction.
                    # Reuse their central directories until close(), but don't
                    # hold open the many optional archives of large mods.
                    archive=ZipFile(path)
                    if not index:
                        self.archives[path]=archive
                    try:
                        for entry in archive.infolist():
                            key = entry.filename.replace('\\','/').lower().removeprefix('interface/')
                            if self.wanted(key) or index and not menu and self.preview_asset(key):
                                self.files[key] = index,path,entry.filename,entry.CRC
                    finally:
                        if index:
                            archive.close()
                folders=('set/dynamic_campaign','set/multiplayer/units/conquest','interface/scene','scene','set/stuff','set/breed/mp','interface/pages/main/dynamic_campaign','set/breed/presets/perks','set/ability')
                for sub in ('set/ballistics.set','set/small_firearms_accuracy.inc'):
                    path=folder/sub
                    if path.is_file():
                        self.files[sub]=index,path,None,None
                if index:
                    folders+=('interface/pages/multi','interface/skin/game/button','skin/game/button')
                    if not menu:
                        folders+=('entity','texture/common')
                for sub in folders:
                    directory=folder/sub
                    if directory.is_dir():
                        for path in sorted(directory.rglob('*')):
                            key=path.relative_to(folder).as_posix().lower().removeprefix('interface/')
                            if (self.wanted(key) or index and self.preview_asset(key)) and path.is_file():
                                self.files[key]=index,path,None,None
            self.conquest_sets=sorted((k for k in self.files if k.startswith(BASE) and k.endswith('.set')),
                                      key=lambda k:(self.files[k][0],k))
        except Exception:
            self.close()
            raise

    @staticmethod
    def preview_asset(key):
        return (key.removeprefix('entity/').startswith(('humanskin/','-vehicle/','inventory/')) and
                key.endswith(('.mdl','.ply','.mtl')) or
                key.removeprefix('texture/common/').startswith(('_hum/','_vehicle/','_weapon/','_military/')) and key.endswith('.dds'))

    @staticmethod
    def wanted(key):
        return (key.startswith(('set/stuff/','pages/multi/flag_','pages/multi/load_flag_')) or key in ('set/ballistics.set','set/small_firearms_accuracy.inc') or
                key.startswith((BASE,DC,'set/breed/mp/','set/breed/presets/perks/','set/ability/')) and key.endswith(('.set','.inc')) or
                key.startswith(('skin/game/button/region_','scene/unit_icon/','scene/portrait_squad/','scene/portrait/','scene/unit_icon_small/','scene/squad/','pages/main/dynamic_campaign/'))
                and key.endswith(('.ebm','.png','.dds','.tga')))

    def close(self):
        for archive in self.archives.values():
            archive.close()
        self.archives.clear()

    def names(self):
        if hasattr(self,'_names'):
            return self._names
        result={}
        for folder in self.layers:
            loc=folder.parent/'localizations'
            archive=loc/'default.pak'
            def parse(data):
                for key,value in re.findall(r'msgctxt "desc/(?:squad|entity|human|ammo)/([^"]+)"\s*msgid "([^"\n]+)"',data):
                    result[key]=re.sub(r'<[^>]+>', '',value).strip()
            if archive.is_file() and is_zipfile(archive):
                with ZipFile(archive) as z:
                    for key in z.namelist():
                        if '/desc/' in key and key.endswith('.pot'):
                            parse(z.read(key).decode('utf-8',errors='replace'))
            for path in loc.glob('default/interface/text/desc/*.pot'):
                parse(path.read_text(encoding='utf-8',errors='replace'))
        self._names=result
        return result

    def read(self,key):
        _,path,entry,_=self.files[key]
        if entry is None:
            return path.read_bytes()
        if path not in self.archives:
            self.archives[path]=ZipFile(path)
        return self.archives[path].read(entry)

    def text(self,key,stack=()):
        check(key not in stack and len(stack)<16,'Circular include in '+key)
        data=re.sub(r';[^\r\n]*','',self.read(key).decode('latin1'))
        def include(m):
            target=(Path(key).parent/m[1]).as_posix().lower()
            check(target in self.files,'Missing rules include '+target)
            return self.text(target,stack+(key,))
        return re.sub(r'\(include\s+"([^"]+)"\s*\)',include,data)

    def icon(self,name):
        options=[]
        for group in ('portrait_squad','unit_icon','unit_icon_small','squad'):
            for suffix in ('.ebm','_00.tga','_00.dds','_00.png','.dds','.png','.tga'):
                key=f'scene/{group}/{name.lower()}{suffix}'
                if key in self.files:
                    options.append(key)
        if options:
            key=max(options,key=lambda k:self.files[k][0])
            if key.endswith('.ebm'):
                frame=re.search(rb'\{frame\s+"([^"]+)"',self.read(key),re.I)
                if not frame:
                    return None
                key=key.rsplit('/',1)[0]+'/'+frame[1].decode('latin1').lower()
                if key not in self.files:
                    return None
            crc=self.files[key][3]
            return [key,crc if crc is not None else zlib.crc32(self.read(key))]

    def merged(self,prefix):
        return '\n'.join(self.text(k) for k in self.conquest_sets if k.startswith(BASE+prefix))


def economy(data):
    def field(name):
        match=re.search(r'\{'+name+r'\s+([\d.\s]+)',data,re.I)
        check(match,'Missing campaign setting '+name)
        return match[1].split()
    balances={key.lower():num for key,num in re.findall(r'\{(MP|AP|SP|RP)\s+\{StartVal\s+([\d.]+)',data,re.I)}
    caps=list(map(int,field('StageCP')))
    check(len(caps)==5 and len(balances)==4,'Unsupported resource or stage configuration')
    rate=re.search(r'\{ResupplyCost\s*\{Human\s*(.*?)\n\s*\}',data,re.S)
    weight=re.search(r'\{Weight\s+([\d.]+)\s+AP\}',rate[1]) if rate else None
    special=re.search(r'\{SpecialCP\s+(\d+)\s*\}',data,re.I)
    return dict(start=balances,caps=caps,total=int(field('GlobalMaxCP')[0]),special=int(special[1]) if special else 0,sell=field('SellFactor')[0],
                ammo_rate=weight[1] if weight else None)


def research_grid(vfs,side):
    key=DC+'unit_research_'+side+'.set'
    raw=re.sub(r';[^\r\n]*','',vfs.read(key).decode('latin1'))
    sources=re.findall(r'\(include\s+"unit_research_(\w+)\.inc"\s*\)',raw)
    members=sources or [side]
    text=vfs.text(key)
    # Valour lays out coalition trees by calling named grids with row offsets.
    offsets={name:(Decimal(x),Decimal(y)) for name,x,y in
             re.findall(r'\("(research_\w+)"\s+column\(([\d.-]+)\)\s+row\(([\d.-]+)\)',raw)}
    if offsets:
        def expand(match):
            if match[1] not in offsets:
                return ''
            x,y=offsets[match[1]]
            return re.sub(r'\(\+\s*([\d.-]+)\s+%(column|row)\s*\)',
                          lambda m:str(Decimal(m[1])+(x if m[2]=='column' else y)),match[2])
        text=re.sub(r'\(define\s+"(research_\w+)"(.*?)^\s*\)\s*$',expand,text,flags=re.S|re.M)
    tech={}
    for upgrade,name,req,rp,x,y in re.findall(r'\{\s*(tech\s+)?"([^"]+)"\s*requires\s*"([^"]*)"\s*costs\s+([\d.]+)\s+position\s+(-?[\d.]+)\s+(-?[\d.]+)',text,re.I):
        tech[name]=dict(requires=req.split(),rp=rp,pos=[float(x),float(y)])
        if upgrade:
            tech[name]['upgrade']=True
    for name,x,y in re.findall(r'\{"([^"]+)"\s+([\d.]+)\s+([\d.]+)\s*\}',text):
        tech.setdefault(name,dict(requires=[],rp='0',pos=[float(x),float(y)]))
    return members,tech


def faction_rules(vfs,side,classes,templates):
    soldiers={}
    for path,kind,cost in re.findall(r'\{\s*"(mp/[^"]+)"\s*\("([^"]+)"[^{}]*?cost\(([\d.]+)\)',vfs.merged('inf_'+side)):
        if kind in classes:
            soldiers[path]=(Decimal(cost),classes[kind])
    units={}
    skipped=[]
    text=vfs.merged('units_'+side)
    entries=list(re.finditer(r'\{\s*"([^"]+)"([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}|(\("squad_\w+"[^\r\n]+)',text))
    # Carrier macros reference multiple bare vehicles, often declared later.
    # Their default crews are replaced by the explicit passengers in the macro.
    chassis={}
    for entry in entries:
        raw=entry[2]
        if raw and re.search(r'\("vehicle\d*"',raw):
            cp=re.search(r'\bcp\((\d+)\)',raw)
            price=re.search(r'\{cost\s+([\d.]+)',raw)
            if cp:
                chassis[entry[1]]=(int(cp[1]),Decimal(price[1]) if price else None)
    for entry in entries:
        raw=entry[2] or entry[3]
        args=dict(re.findall(r'(\w+)\(([^()]*)\)',raw))
        # British tech also includes Canadian and Polish units tagged for Britain.
        if not args.get('side') or side not in (args['side'],args.get('tag')):
            continue
        if not entry[1] and 'name' not in args:
            continue
        name=entry[1] or args['name']+'('+args['side']+')'
        macro=re.search(r'\("([^"]+)"',raw)
        units.pop(name,None)
        support=re.search(r'\{cost_sp\s+([\d.]+)\}',raw)
        if support and args.get('vehicle'):
            vehicle=args['vehicle']
            units[name]=dict(sp=support[1],mp='0',cp=chassis[vehicle][0] if vehicle in chassis else int(args.get('cp',0)),
                             crew=[],crew_cost=[],vehicles=[[0,vehicle]],vehicle=vehicle,
                             icon=vfs.icon(name) or vfs.icon(vehicle))
            continue
        if not macro or macro[1] not in templates or 'nobuy' in macro[1]:
            skipped.append(name)
            continue
        price=re.search(r'\{cost\s+([\d.]+)',raw)
        mp=Decimal(price[1]) if price else Decimal(0)
        cp=int(args.get('cp','0'))
        people=[]
        vehicles=[]
        # Follow the host macro's member order, including repeated transport crews.
        complete=False
        for token in templates[macro[1]].replace('(',' ').replace(')',' ').split():
            if token=='*' or token.startswith('%vehicle'):
                vehicle=entry[1] if token=='*' else args.get(token[1:])
                if not vehicle or token=='*' and not price:
                    break
                # Numbered carriers and allied detachments draw vehicles from
                # the parent faction's table. Charge each bare chassis once.
                if re.fullmatch(r'%vehicle\d+',token) or token=='%vehicle' and args['side']!=side:
                    if vehicle not in chassis or chassis[vehicle][1] is None:
                        break
                    weight,cost=chassis[vehicle]
                    cp+=weight
                    mp+=cost
                vehicles.append((len(people)+len(vehicles),vehicle))
            elif token.startswith('mp/'):
                breed=re.sub(r'%(\w+)',lambda m:args.get(m[1],m[0]),token)
                path,_,count=breed.partition(':')
                if count=='0' and 'vehicle1' in args:  # Optional carrier passenger.
                    continue
                if path not in soldiers or not count.isdigit() or not 1<=int(count)<=100:
                    break
                people.extend([path]*int(count))
            else:
                break
        else:
            complete=True
        if not complete or not people:
            skipped.append(name)
            continue
        vehicle=vehicles[0][1] if vehicles else None
        for person in people:
            cost,weight=soldiers[person]
            mp+=cost
            cp+=weight
        if 'scf' in args:
            mp=(mp*Decimal(args['scf'])).quantize(Decimal(1),rounding='ROUND_HALF_UP')
        if mp<=0:
            skipped.append(name)
            continue
        units[name]=dict(mp=format(mp.normalize(),'f'),cp=cp,crew=people,vehicle=vehicle,vehicles=vehicles,crew_cost=[str(soldiers[p][0]) for p in people],
                         icon=vfs.icon(name) or (vfs.icon(vehicle) if vehicle else None) or
                         (vfs.icon(name[:-len(side)-1]) if name.endswith('_'+side) else None))
    return units,skipped


def catalog(vfs,info,host_cp=None,host_units=None):
    tier=int(info.get('resources','1'))
    check(0<=tier<len(TIERS),'Unsupported resource tier')
    rules=economy(vfs.text(DC+'resources_'+TIERS[tier]+'.set'))
    classes={}
    for section in vfs.merged('settings_inf').split('(define')[1:]:
        kind=re.search(r'"([^"]+)"',section)
        cp=re.search(r'\{cp\s+(-?\d+)\}',section)
        if kind and cp:
            classes[kind[1]]=int(cp[1])
    templates=dict(re.findall(r'\(define\s+"([^"]+)"(?:(?!\(define).)*?\{content\s+"([^"]+)"',vfs.merged('settings'),re.S))
    factions={}
    cache={}
    captures={}
    ambiguous=set()
    for key in sorted(k for k in vfs.files if k.startswith(DC+'unit_research_')):
        match=re.fullmatch(DC+r'unit_research_([a-z0-9_]+)\.set',key)
        if match:
            members,tech=research_grid(vfs,match[1])
            available={}
            skipped=set()
            for member in members:
                if member not in cache:
                    cache[member]=faction_rules(vfs,member,classes,templates)
                units,unsupported=cache[member]
                available.update(units)
                skipped.update(unsupported)
                # Enemy vehicles can return from a battle. Keep their catalog
                # costs and crew definitions separate from recruitable units.
                for name,spec in units.items():
                    if spec.get('vehicles') and 'sp' not in spec:
                        if captures.setdefault(name,spec)!=spec:
                            ambiguous.add(name)
            if match[1]==info['enemyArmy']:
                continue
            # The data files also declare AI-only variants outside the grid.
            # Keep costs for existing host squads without offering them for sale
            # or changing the catalog exchanged with older clients.
            if host_cp is not None:
                host_cp[match[1]]={name:unit['cp'] for name,unit in available.items()}
            if host_units is not None:
                host_units[match[1]]=available
            available={k:u for k,u in available.items() if k in tech or
                       k.startswith(('single_officer(','single_medic(','single_tankman('))}
            if available and tech:
                factions[match[1]]=dict(units=available,tech=tech,
                                        skipped=sorted((skipped&tech.keys())-available.keys()))
    check(info['army'] in factions,'Missing rules for host faction')
    ammo={}
    for key in vfs.files:
        if not key.endswith('.ammo'):
            continue
        data=vfs.read(key).decode('latin1')
        block=re.search(r'\{block\s+(\d+)\}',data)
        weight=re.search(r'\{weight\s+([\d.]+)\}',data)
        if block and weight:
            ammo[key.rsplit('/',1)[-1].replace('.',' ')]=[int(block[1]),weight[1]]
    for name in ambiguous:
        captures.pop(name,None)
    return dict(version=1,economy=rules,factions=factions,mods=info.get('mods',''),ammo=ammo,
                captures=captures)


def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()
