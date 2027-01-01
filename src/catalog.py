"""Read-only Conquest rules from the installed game and the save's ordered mod list."""
from collections import defaultdict
import posixpath
from unit_pricing import UnitTable
from zipfile import ZipFile, is_zipfile
from decimal import Decimal
import hashlib
import json
import re
import zlib
from conquest import check
from mod_stack import layer_dirs as mod_dirs

BASE = 'set/multiplayer/units/conquest/'
DC = 'set/dynamic_campaign/'
TIERS = ('low','standard','high','very_high')


def _relative(source, reference):
    # Resolve only against the virtual index, never the host filesystem.
    ref=reference.replace('\\','/').lower()
    return posixpath.normpath(posixpath.join(posixpath.dirname(source),ref)).lstrip('/')


def _gameplay(key):
    # Inventory definitions under set/stuff often have no extension.
    return key.startswith('set/') or (key.startswith(('script/','map/','entity/','properties/')) and
            key.endswith(('.set','.inc','.def','.ext','.lua','.mi','.info','.ammo','.weapon','.pattern','.map','/map')))


class Resources:
    def __init__(self, root, mods, *, menu=None):
        self.mods=mods
        self.files = {}
        self.archives = {}
        self.layers = [root/'resource',*mod_dirs(root,mods)]
        self.mod_notice=''
        unit_files=defaultdict(set)
        def index_file(key,record):
            self.files[key]=record
            if record[0] and key.startswith(BASE+'units_') and key.endswith('.set'):
                unit_files[record[0]].add(key)
        gameplay={}
        try:
            for index,folder in enumerate(self.layers):
                if index:
                    # mod.info deletions mask lower layers, before the current
                    # mod supplies replacements at any of the same paths.
                    info=folder.parent/'mod.info'
                    if info.is_file():
                        raw=info.read_text('utf-8-sig',errors='replace').lower().replace('\\','/')
                        raw=re.sub(r';[^\r\n]*','',raw)
                        masks=[p.removeprefix('interface/') for p in re.findall(
                            r'\{\s*delete\s+"resource/([^"]+)"\s*\}',raw)]
                        deleted=tuple(p for p in masks if p.endswith('/'))
                        exact={p for p in masks if not p.endswith('/')}
                        for paths in (self.files,gameplay):
                            for key in list(paths):
                                if key in exact or key.startswith(deleted):
                                    del paths[key]
                    packages=sorted(folder.rglob('*.pak'))
                else:
                    packages=[] if menu=='load' else [folder/'gamelogic.pak']
                    packages.append(folder/'interface/interface.pak')
                    if not menu:
                        packages.append(folder/'interface/scene.pak')
                for path in packages:
                    if not path.is_file():
                        continue
                    check(is_zipfile(path),f'Cannot read {path.name} from {folder.parent.name}. Check the installed files.')
                    # Base packs are read again during catalog construction.
                    # Reuse their central directories until close(), but don't
                    # hold open the many optional archives of large mods.
                    archive=ZipFile(path)
                    if not index:
                        self.archives[path]=archive
                    try:
                        mount=path.parent.relative_to(folder).as_posix().lower()
                        layout_pack=mount.split('/',1)[0] in ('interface','layout')
                        for entry in archive.infolist():
                            key=entry.filename.replace('\\','/').lower().lstrip('/')
                            # Skin reads base artwork directly. Mount the complete
                            # layout tree so masks also apply to shared components.
                            if not index and path.name=='interface.pak' and not key.endswith('.xml'):
                                continue
                            # E.g. resource/map/multi.pak stores multi/... while
                            # a conversion's root pack stores map/multi/...
                            if index and mount!='.' and not key.startswith(mount+'/'):
                                # Nested interface packs may already name a view
                                # from the interface root instead of their folder.
                                if not (layout_pack and key.startswith(('layout/','interface/layout/'))
                                        and key.endswith('.xml')):
                                    key=mount+'/'+key
                            if index and not menu and _gameplay(key) and not entry.is_dir():
                                gameplay[key]=entry.CRC
                            key=key.removeprefix('interface/')
                            if (self.menu_asset(key) or menu!='load' and self.wanted(key) or
                                    index and not menu and self.preview_asset(key)):
                                index_file(key,(index,path,entry.filename,entry.CRC))
                    finally:
                        if index:
                            archive.close()
                folders=('set/dynamic_campaign','set/multiplayer/units/conquest','interface/scene','scene',
                         'set/stuff','set/breed','interface/pages/main/dynamic_campaign','set/ability')
                if index or menu!='load':
                    for sub in ('set/ballistics.set','set/small_firearms_accuracy.inc'):
                        path=folder/sub
                        if path.is_file():
                            self.files[sub]=index,path,None,None
                if index:
                    folders=('set','interface/scene','scene','interface/pages/main/dynamic_campaign','map','texture/missions','script',
                             'interface/pages/multi','interface/skin/game/button','skin/game/button','interface/text','text')
                    if not menu:
                        folders+=('entity','texture','common','properties')
                        folders=tuple(f for f in folders if f!='texture/missions')
                if menu=='load':
                    folders=()
                folders+=('interface/layout','layout')
                if index or (menu and menu!='load'):
                    folders=tuple(f for f in folders if not f.endswith('skin/game/button'))
                    folders+=('interface/skin/game','skin/game',
                              'interface/font','font')
                    if index:
                        folders=tuple(f for f in folders if not f.startswith('interface/pages/'))
                        folders+=('interface/pages','pages')
                for sub in folders:
                    directory=folder/sub
                    if directory.is_dir():
                        for path in sorted(directory.rglob('*')):
                            key=path.relative_to(folder).as_posix().lower().removeprefix('interface/')
                            if index and not menu and _gameplay(key) and path.is_file():
                                with path.open('rb') as stream:
                                    crc=0
                                    for chunk in iter(lambda:stream.read(1024*1024),b''):
                                        crc=zlib.crc32(chunk,crc)
                                gameplay[key]=crc
                            if (self.menu_asset(key) or menu!='load' and self.wanted(key) or
                                    index and not menu and self.preview_asset(key)) and path.is_file():
                                index_file(key,(index,path,None,None))
            # Peers may have the same Workshop IDs but different updates.
            # Compare effective rules and scripts without sharing local paths.
            self.gameplay_id=digest(gameplay)
            self.conquest_sets=sorted((k for k in self.files if k.startswith(BASE) and k.endswith('.set')),
                                      key=lambda k:(self.files[k][0],k))
            if unit_files:
                self.mod_notice=self._unit_notice(unit_files)
            if mods and menu!='load':
                from conversion import multiplayer_armies
                self.multiplayer_only=bool(multiplayer_armies(self))
        except Exception:
            self.close()
            raise

    def _unit_notice(self,unit_files):
        """Explain shadowed patches and unresolved unit macros without reordering mods."""
        def label(index):
            folder=self.layers[index].parent
            try:
                info=(folder/'mod.info').read_text('utf-8-sig',errors='replace')
            except OSError:
                return folder.name
            match=re.search(r'^\s*\{name\s+"([^"\r\n]+)"',info,re.I|re.M)
            return match[1][:48] if match else folder.name
        # A complete ruleset normally expects its unit lists to be patched.
        # Warn about a unit patch losing all its changes, not the reverse.
        rulesets={entry[0] for key,entry in self.files.items()
                  if key.startswith((BASE+'settings',DC+'unit_research_'))}
        for index,keys in unit_files.items():
            winners={self.files[key][0] for key in keys if key in self.files}
            if index not in winners and index not in rulesets:
                winner=label(next(iter(winners))) if len(winners)==1 else 'later mods'
                return f'All unit lists from {label(index)} are overridden by {winner}. Check the GoH mod order.'
        # A patch can reference templates supplied only by a missing parent.
        # Include definitions local to a unit table, including nested includes.
        defined=set()
        calls={}
        for key in self.conquest_sets:
            data=self.text(key)
            defined.update(re.findall(r'\(define\s+"([^"]+)"',data,re.I))
            index=self.files[key][0]
            if index and key in unit_files.get(index,()):
                for name in re.findall(r'\("([^"]+)"\s+[^(){}]*\bside2?\(',data):
                    calls.setdefault(name,index)
        for name,index in calls.items():
            if name not in defined:
                return f'{label(index)} needs the missing unit template {name}. Check required mods in GoH.'
        return ''

    @staticmethod
    def menu_asset(key):
        return (key.startswith('layout/') and key.endswith('.xml') or
                key.startswith(('skin/game/','pages/main/','font/')) and
                key.endswith(('.tga','.dds','.png','.fnt')))

    @staticmethod
    def preview_asset(key):
        if key.startswith('properties/') and key.endswith('.ext'):
            return True  # Vehicle inventory sizes can override properties.pak.
        if key.startswith('properties/human/'):
            return key.endswith(('.ext','.inc'))
        return (key.endswith(('.mdl','.ply','.mtl','.def','.dds','.tga','.inc','.ext')) and
                (key.removeprefix('entity/').startswith(('humanskin/','-vehicle/','inventory/','[_all_models]/')) or
                 key.startswith(('common/','texture/','_hum/','_vehicle/','_weapon/','_military/'))))

    @staticmethod
    def wanted(key):
        return (key.startswith(('set/stuff/','pages/multi/flag_','pages/multi/load_flag_','pages/multi/result_flag_')) or
                key.startswith('map/multi/') and key.endswith(('/preview.ebm','/minimap.ebm','/header.ebm')) or
                key.startswith('texture/missions/') and key.endswith(('.dds','.png','.tga','.ebm')) or
                key.startswith('script/multiplayer/') and key.endswith('.lua') or
                key.startswith('set/') and key.endswith(('.set','.inc')) or
                key.startswith('text/') and key.endswith('.pot') or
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
        def parse(data):
            for key,value in re.findall(r'msgctxt\s+"desc/(?:squad|entity|human|ammo|weapon|stuff)/([^"]+)"\s*msgid\s+"((?:[^"\\]|\\.)+)"',data,re.I):
                label=re.sub(r'<[^>]+>', '',value).replace(r'\"','"').strip()
                if label:
                    result[key.lower()]=label
        embedded={}
        for key,record in self.files.items():
            if key.startswith('text/') and key.endswith('.pot'):
                embedded.setdefault(record[0],[]).append(key)
        for index,folder in enumerate(self.layers):
            for key in sorted(embedded.get(index,())):
                parse(self.read(key).decode('utf-8-sig',errors='replace'))
            loc=folder.parent/'localizations'
            archive=loc/'default.pak'
            if archive.is_file() and is_zipfile(archive):
                with ZipFile(archive) as z:
                    for key in z.namelist():
                        # Conversions split descriptions by subject and faction.
                        if key.lower().endswith('.pot') and (index or '/desc/' in key.lower().replace('\\','/')):
                            parse(z.read(key).decode('utf-8',errors='replace'))
            for path in sorted(loc.glob('default/interface/text/**/*.pot')):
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
        data=self.read(key).removeprefix(b'\xef\xbb\xbf').decode('latin1')
        data=re.sub(r'("(?:[^"\\]|\\.)*")|;[^\r\n]*',lambda m:m[1] or '',data)
        def include(m):
            target=_relative(key,m[1])
            check(target in self.files,'Missing rules include '+target)
            return self.text(target,stack+(key,))
        return re.sub(r'\(\s*include\s+"([^"]+)"\s*\)',include,data,flags=re.I)

    def icon(self,name,*,crew=()):
        options=[]
        for group in ('portrait_squad','unit_icon','unit_icon_small','squad','portrait'):
            for suffix in ('.ebm','_00.tga','_00.dds','_00.png','.dds','.png','.tga'):
                key=f'scene/{group}/{name.lower()}{suffix}'
                if key in self.files:
                    options.append(key)
        # A multiplayer unit_icon is a different resource, not an override
        # of a Conquest portrait_squad supplied by a dependency.
        for key in sorted(options,key=lambda k:(k.startswith('scene/portrait_squad/'),self.files[k][0]),reverse=True):
            if key.endswith('.ebm'):
                frame=re.search(rb'\{frame\s+"([^"]+)"',self.read(key),re.I)
                if not frame:
                    continue
                key=_relative(key,frame[1].decode('latin1')).removeprefix('interface/')
                if key not in self.files:
                    continue
            crc=self.files[key][3]
            return [key,crc if crc is not None else zlib.crc32(self.read(key))]
        # Use an actual member's breed portrait when no unit artwork exists.
        from unit_art import breed_portrait
        for member in dict.fromkeys(crew):
            breed='set/breed/'+member.lower().replace('\\','/')+'.set'
            if breed not in self.files:
                continue
            data=re.sub(r';[^\r\n]*','',self.read(breed).decode('latin1'))
            portrait=breed_portrait(data)
            if portrait:
                key='scene/portrait/'+portrait+'.tga'
                if key in self.files:
                    crc=self.files[key][3]
                    return [key,crc if crc is not None else zlib.crc32(self.read(key))]

    def merged(self,prefix):
        return '\n'.join(self.text(k) for k in self.conquest_sets if k.startswith(BASE+prefix))


def economy(data):
    from conquest import blocks
    from unit_pricing import _end, _number

    def fields(body):
        # Read direct children only. Bot budgets and map rewards can reuse
        # player setting names. Later declarations override included defaults.
        result={}
        for block in blocks('{settings '+body+'}', 'settings'):
            name=re.match(r'\{\s*([^\s{}]+)',block)
            check(name,'Invalid campaign resource setting')
            key=name[1].lower()
            value=block[name.end():-1].strip()
            if key in result and value.startswith('{') and result[key].startswith('{'):
                # A partial Resources override can change just one balance.
                value=result[key]+' '+value
            result[key]=value
        return result

    def number(raw,name):
        try:
            value=_number(raw)
        except ValueError as exc:
            raise ValueError('Invalid or missing campaign setting '+name) from exc
        check(value>=0,'Negative campaign setting '+name)
        return format(value,'f') if raw.startswith('(') else raw

    def values(raw):
        # StageCP and SellFactor can contain several SDL expressions.
        while raw:
            end=_end(raw,1,'(') if raw.startswith('(') else len(raw.split(None,1)[0])
            check(end==len(raw) or raw[end].isspace(),'Missing campaign value separator')
            yield raw[:end]
            raw=raw[end:].lstrip()

    def limit(raw,name):
        value=Decimal(number(raw,name))
        cp=_points(value)
        check(Decimal(str(cp))==value,'Unsupported precision for '+name)
        return cp

    data=re.sub(r'("(?:[^"\\]|\\.)*")|;[^\r\n]*',lambda m:m[1] or '',data)
    settings=fields(data)
    if len(settings)==1:  # The game's tier wrapper, e.g. {VeryHigh ...}
        settings=fields(next(iter(settings.values())))
    resources=fields(settings['resources']) if 'resources' in settings else settings
    balances={key:number(fields(resources.get(key,'')).get('startval',''),key.upper()+' StartVal')
              for key in ('mp','ap','sp','rp')}
    if 'resources' in settings:
        for key,body in resources.items():
            if key not in balances and body.startswith('{'):
                start=fields(body).get('startval')
                if start is not None:
                    balances[key]=number(start,key.upper()+' StartVal')
        from conquest import resource_keys
        resource_keys({'economy':{'start':balances}})
    stages=list(values(settings.get('stagecp','')))
    check(1<=len(stages)<=5,'StageCP must define 1 to 5 deployment stages. Slot 6 is reserved for support.')
    caps=[limit(raw,'StageCP') for raw in stages]
    total=limit(settings.get('globalmaxcp',''),'GlobalMaxCP')
    special=limit(settings.get('specialcp','0'),'SpecialCP')
    # SellFactor is either a single MP factor or an MP/SP/AP/RP vector.
    sell=number(next(values(settings.get('sellfactor','')),''), 'SellFactor')
    captured=settings.get('scavengedvehiclesellfactor')
    scavenged_sell=(number(next(values(captured),''),'ScavengedVehicleSellFactor')
                    if captured is not None else sell)
    human=fields(settings.get('resupplycost','')).get('human','')
    weight=re.fullmatch(r'([\d.]+)\s+AP',fields(human).get('weight',''),re.I)
    return dict(start=balances,caps=caps,total=total,special=special,sell=sell,scavenged_sell=scavenged_sell,
                ammo_rate=weight[1] if weight else None)


def research_grid(vfs,side):
    from research_rules import read_grid
    return read_grid(vfs,DC+'unit_research_'+side+'.set',side,_relative)


def _points(value):
    return int(value) if value==int(value) else float(value)


def faction_rules(vfs,side,table,*,research_only=None,for_sale=None):
    units={}
    skipped=[]
    for entry in table.units:
        raw,args,name,macro=entry.raw,entry.args,entry.name,entry.macro
        # British tech also includes Canadian and Polish units tagged for Britain.
        tags=args.get('tag','').split()+args.get('coalition','').split()
        if side!=args['side'] and side not in tags:
            continue
        units.pop(name,None)
        if for_sale is not None:
            for_sale.discard(name)
            if not entry.restricted and entry.button:
                for_sale.add(name)
        # MACE's build actions unlock construction in battle. They are not
        # entities to instantiate in the player's army.
        if research_only is not None:
            research_only.discard(name)
            if macro=='emplacement_buildable' and args.get('action')==name:
                research_only.add(name)
                continue
        support=re.search(r'\{cost_sp\s+([\d.]+)\}',raw)
        action=re.search(r'\{action\s+"(?:airstrike:|callin_)',raw)
        # A support aircraft may declare its own chassis with '*' instead
        # of passing a separate vehicle to the support template.
        vehicle=args.get('vehicle')
        if support and action and re.match(r'\s*\*(?=\s|\(|$)',entry.content):
            vehicle=name
        if support and vehicle:
            chassis=table.chassis.get(vehicle.lower())
            units[name]=dict(sp=support[1],mp='0',cp=_points(chassis[1] if chassis else entry.cp),
                             crew=[],crew_cost=[],vehicles=[[0,vehicle]],vehicle=vehicle,
                             icon=vfs.icon(name) or vfs.icon(vehicle))
            continue
        price=entry.price
        if not entry.content or price is None or 'nobuy' in macro:
            skipped.append(name)
            continue
        members=[]
        cp=0
        people=[]
        crew_cost=[]
        vehicles=[]
        # GoH looks up each content token by its exact unit ID. '*' refers
        # to the parent itself, whose base MP is already part of the total.
        complete=False
        for token in entry.content.replace('(',' ').replace(')',' ').split():
            path,separator,count=token.partition(':')
            if not separator:
                count='1'
            if not count.isdigit() or len(count)>3 or int(count)>100:
                break
            count=int(count)
            if not count:
                continue
            if '%' in path:
                break
            key=path.lower()
            if key.startswith('mp/'):
                if key in table.soldiers:
                    row=table.soldiers[key]
                    if row is None:
                        break
                    cost,weight=row
                elif ('set/breed/'+key+'.set' in vfs.files and
                      re.fullmatch(r'mp/(?:[\w.-]+/)+[\w.-]+',key)):
                    # A breed is a spawn definition. Only a registered Conquest
                    # member contributes MP/CP. Never borrow another era's price.
                    cost,weight=Decimal(0),0
                else:
                    break
                crew_cost.extend([str(cost*price.factor)]*count)
                people.extend([path]*count)
            else:
                if path=='*' or key==name.lower():
                    path=name
                    cost,weight=Decimal(0),entry.cp
                else:
                    chassis=table.chassis.get(key)
                    if chassis is None:
                        # Transport and artillery macros may refer directly
                        # to a spawnable entity with no separate unit row.
                        if key in table.chassis or not re.fullmatch(r'[\w.-]+',key):
                            break
                        cost,weight=Decimal(0),0
                    else:
                        cost,weight=chassis
                for _ in range(count):
                    vehicles.append((len(people)+len(vehicles),path))
            cp+=weight*count
            members.append((cost,count))
        else:
            complete=True
        # Some conversions include crewless equipment and off-map actions.
        standalone=entry.content.strip()=='*' and entry.button=='vehicles'
        empty_crew=args.get('crew','').endswith(':0') and (macro=='vehicle' or action)
        # Unmanned squads can charge only for a referenced chassis. Require
        # explicit empty seats and a priced member, never an unknown entity.
        unmanned=(not people and not price.base and not action and len(vehicles)==1
                  and vehicles[0][1]==args.get('vehicle') and re.search(r'\(\s*\)\s*$',entry.content))
        crewless=vehicles and not entry.restricted and (unmanned or price.base and (standalone or empty_crew))
        mp=price.total(members)
        if not complete or not (people or crewless) or mp<=0:
            skipped.append(name)
            continue
        vehicle=vehicles[0][1] if vehicles else None
        cp=_points(cp)
        units[name]=dict(mp=format(mp.normalize(),'f'),cp=cp,crew=people,vehicle=vehicle,vehicles=vehicles,crew_cost=crew_cost,
                         icon=vfs.icon(name,crew=people) or (vfs.icon(vehicle) if vehicle else None) or
                         (vfs.icon(name[:-len(side)-1]) if name.endswith('_'+side) else None))
        if action:
            # Some conversions charge MP for a scripted support action. Its
            # display vehicle must never be spawned as a regular squad.
            units[name]['offmap']=True
        # Officers in some mods grant capacity. Keep the source of the credit
        # so a malformed negative price cannot be mistaken for an officer.
        if cp<0 and any((table.soldiers.get(p.lower()) or (0,0))[1]<0 for p in people):
            units[name]['command_bonus']=-cp
    return units,skipped


NO_CONQUEST='This mod doesn\u2019t support Conquest'


def require_conquest(files):
    if getattr(files,'multiplayer_only',False):
        raise ValueError(NO_CONQUEST)
    if isinstance(files,Resources) and files.mods:
        # Ordinary add-ons inherit the game's intact roster. A total
        # conversion can instead remove these paths through mod.info.
        if (not all(DC+key in files.files for key in ('values.set','map_points.set')) or
                not any(k.startswith(DC+'unit_research_') for k in files.files) or
                not (files.conquest_sets or 'set/multiplayer/units/roster_conquest.set' in files.files)):
            raise ValueError(NO_CONQUEST)


def catalog(vfs,info,host_cp=None,host_units=None):
    require_conquest(vfs)
    tier=int(info.get('resources','1'))
    check(0<=tier<len(TIERS),'Unsupported resource tier')
    rules=economy(vfs.text(DC+'resources_'+TIERS[tier]+'.set'))
    table=getattr(vfs,'conversion_table',None)
    if table is None:
        roster='set/multiplayer/units/roster_conquest.set'
        table=UnitTable(vfs.text(roster) if roster in vfs.files else vfs.merged(''))
    factions={}
    cache={}
    captures={}
    ambiguous=set()
    conversion=getattr(vfs,'conversion_players',None)
    grids=([DC+'unit_research_'+s+'.set' for s in conversion] if conversion else
           [k for k in vfs.files if k.startswith(DC+'unit_research_')])
    for key in sorted(grids):
        match=re.fullmatch(DC+r'unit_research_([a-z0-9_-]+)\.set',key)
        if match:
            if conversion:
                from conversion import grid
                members,tech=[match[1]],grid(vfs,match[1])
            else:
                members,tech=research_grid(vfs,match[1])
            available={}
            direct=set()
            for member in members:
                if member not in cache:
                    upgrades=set()
                    for_sale=set()
                    units,_=faction_rules(vfs,member,table,research_only=upgrades,for_sale=for_sale)
                    cache[member]=units,upgrades,for_sale
                units,upgrades,for_sale=cache[member]
                direct.difference_update(units)
                direct.update(for_sale)
                for name in upgrades & tech.keys():
                    tech[name]['upgrade']=True
                available.update(units)
                # Enemy vehicles can return from a battle. Keep their catalog
                # costs and crew definitions separate from recruitable units.
                for name,spec in units.items():
                    if (spec.get('vehicles') and (spec['crew'] or spec['vehicle']==name)
                            and 'sp' not in spec and not spec.get('offmap')):
                        if captures.setdefault(name,spec)!=spec:
                            ambiguous.add(name)
            # A mod can use different casing in a grid and a unit declaration.
            # Only resolve unambiguous matches, preserving the grid's save ID.
            canonical={}
            for name in available:
                if canonical.setdefault(name.lower(),name)!=name:
                    canonical[name.lower()]=None
            for name in tech:
                if name in available or tech[name].get('upgrade'):
                    continue
                source=canonical.get(name.lower())
                if source:
                    available[name]=available[source]
            # Store inventory is a roster, not just a list of research nodes.
            # Units with a purchase button and no research gate start unlocked.
            # Keep excluded variants for captured units and existing host squads.
            if host_cp is not None:
                host_cp[match[1]]={name:unit['cp'] for name,unit in available.items()}
            if host_units is not None:
                host_units[match[1]]=available
            gated={k.lower() for k in tech}
            available={k:u for k,u in available.items() if not u.get('owned_only') and
                       (k in tech or (k in direct and k.lower() not in gated and not u.get('offmap')))}
            if available.keys() & tech.keys():
                # Report absent declarations too, while leaving their nodes
                # in the graph for downstream research dependencies.
                skipped=sorted(k for k,t in tech.items() if k not in available
                               and not t.get('upgrade') and k!='conquest_blank')
                factions[match[1]]=dict(units=available,tech=tech,skipped=skipped)
    check(info['army'] in factions,'Missing rules for host faction')
    from maintenance import maintenance_catalog
    vehicle_names={name.lower() for units,_,_ in cache.values() for spec in units.values()
                   for _,name in spec['vehicles']}
    ammo=maintenance_catalog(vfs,table,rules,vfs.text(DC+'resources_'+TIERS[tier]+'.set'),vehicle_names)
    for name in ambiguous:
        captures.pop(name,None)
    if conversion:
        vfs.conversion_factions=factions.copy()
    return dict(version=1,economy=rules,factions=factions,mods=info.get('mods',''),ammo=ammo,
                captures=captures)


def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()
