"""Read region matchups and operation layouts from the active GOH data layers."""
from collections import defaultdict
import os
import random
import re
from typing import NamedTuple
from zipfile import ZipFile

from catalog import DC,research_grid,require_conquest,NO_CONQUEST
from conquest import blocks,check
from mod_stack import save_stack, matches, entries, identity

SIZES=('Short','Normal','Long','Very Long','Unlimited')


class ModMismatch(ValueError):
    """The local GoH mod selection needs to change before deployment."""


def _running_since():
    if os.name=='nt':
        from goh_window import game_started
        return game_started()


def active_mods(home,profile,*,unknown=None):
    """Prefer a completed mount in the running game over its saved preferences."""
    log=home/'log/game.log'
    started=_running_since() if log.is_file() else None
    if started is not None and log.is_file() and log.stat().st_mtime>=started:
        missing=object()
        live=_logged_mods(log,profile,missing,completed=True)
        if live is not missing:
            return live
    folder=home/'profiles'/profile
    for name in ('options.set','settings.set'):
        path=folder/name
        if path.is_file():
            data=re.sub(r';[^\n]*','',path.read_text(encoding='utf-8-sig',errors='replace'))
            match=re.search(r'\{mods\b([^{}]*)\}',data,re.I)
            if match:
                return match[1].strip() or None
    if started is None and log.is_file():
        return _logged_mods(log,profile,unknown)
    return unknown


def _logged_mods(log,profile,unknown,*,completed=False):
    # GOH logs discovery and deactivation for every subscription. Neither
    # indicates a mount. Only replay the latest application for this profile.
    selected=False
    observed=False
    ready=False
    active={}
    with log.open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            if completed and not line.endswith('\n'):
                continue
            loaded=re.match(r'(?:\[[^]]+\] )?Loading profile (\d+) from file',line)
            if loaded:
                selected=loaded[1]==profile
                if not selected:
                    active.clear()
                    observed=ready=False
            if not selected:
                continue
            if observed and re.match(r'(?:\[[^]]+\] )?STARTUP stage=multiplayer_resources\b',line):
                ready=True
            event=re.match(r'(?:\[[^]]+\] )?Mod: (.*)',line)
            if not event:
                continue
            event=event[1].strip()
            if event in ('applying mods','applying new mods'):
                observed=True
                ready=False
                active.clear()
            elif event.startswith('activate mod '):
                observed=True
                ready=False
                key=event.removeprefix('activate mod ').strip('"')
                check(re.fullmatch(r'[^"{}\\/:]+(?::\d+)?',key),'Invalid active mod name.')
                active[key.partition(':')[0].lower()]=key if ':' in key else key+':0'
            elif event.startswith('disable mod '):
                ready=False
                active.pop(event.removeprefix('disable mod ').lower(),None)
    if not observed or (completed and not ready):
        return unknown
    return ' '.join(f'"{name}"' for name in active.values()) or None


def campaign_mods(home,profile,root=None):
    from conversion import source_stack
    mods=save_stack(active_mods(home,profile))
    return source_stack(root,mods) if root else mods


def _mod_label(root,name):
    match=re.fullmatch(r'mod_(\d+)',name,re.I)
    if match and root:
        info=root.parents[1]/'workshop/content/400750'/match[1]/'mod.info'
        try:
            with info.open(encoding='utf-8-sig',errors='replace') as stream:
                label=re.search(r'\{\s*name\s+"([^"\r\n]{1,96})"',stream.read(8192),re.I)
                if label:
                    return label[1]
        except OSError:
            pass
    return name


def check_mods(home,profile,expected,root=None):
    """Check the local game, not just the files installed on disk."""
    if not profile or not (home/'profiles'/profile).is_dir():
        return
    unavailable=object()
    active=active_mods(home,profile,unknown=unavailable)
    if active is unavailable:
        return
    actual=save_stack(active)
    if root:
        from conversion import source_stack
        expected=source_stack(root,expected)
        actual=source_stack(root,actual)
    if matches(expected,actual):
        return
    if ('jointcommand' in identity(actual) and 'jointcommand' not in identity(expected)
            and tuple(n for n in identity(actual) if n!='jointcommand')==identity(expected)):
        raise ModMismatch('In GoH Mods, disable only JointCommand and click Apply. Keep the Joint Command app open.')
    def order(raw):
        return ' → '.join(_mod_label(root,n) for n in reversed(entries(raw))) or 'no mods'
    raise ModMismatch(f'GoH mods differ. Apply this order in GoH: {order(expected)}. '
                      f'Current order: {order(actual)}.')


def sections(data):
    for block in blocks('{root '+data+'}','root'):
        name=re.match(r'\{\s*([^\s{}]+)',block)
        check(name,'Missing campaign section name.')
        yield name[1].lower(),block[name.end():-1]


def installed_side(files,side,*,enemy=False):
    if not re.fullmatch('[a-z0-9_-]+',side):
        return False
    if getattr(files,'conversion_matchups',None) is not None:
        return side in (files.conversion_enemies if enemy else files.conversion_players)
    return DC+'unit_research_'+side+'.set' in files.files


def lobby_sides(files,regions,info):
    # Only the host's faction is used to create the strategic map. Allies
    # bring their own squads, even from a different theater or the AI nation.
    if getattr(files,'conversion_matchups',None) is not None:
        return set(files.conversion_players)
    return {army for pairs in regions.values() for army,_ in pairs}


def region_maps(maps_text,values_text):
    maps=dict(sections(maps_text))
    values=dict(sections(values_text))
    return _region_maps(maps.get('regions',''),values)


def _region_maps(regions,values):
    modes=set(re.findall(r'"([a-z0-9_-]+)"',values.get('gamemodes','"campaign_capture_the_flag"').lower()))
    pools={}
    for name,body in sections(regions):
        pool=[]
        for field,entries in sections(body):
            if field!='maps':
                continue
            for raw in re.findall(r'\{\s*"([^"]+)"',entries):
                parts=[part.strip().lower() for part in raw.replace('\\','/').split(':')]
                if len(parts) not in (2,3) or parts[1] not in modes:
                    continue
                if len(parts)==3 and not re.fullmatch(r'[1-9]\d*x[1-9]\d*',parts[2]):
                    continue
                folder=parts[0]
                if (folder.startswith('multi/') and not re.search(r'[{}\x00-\x1f]',folder)
                        and all(p.strip(' .') for p in folder.split('/'))):
                    pool.append(':'.join(parts))
        pools[name]=list(dict.fromkeys(pool))
    return pools


def settings(files):
    require_conquest(files)
    maps=dict(sections(files.text(DC+'map_points.set')))
    values=dict(sections(files.text(DC+'values.set')))
    conversion=getattr(files,'conversion_matchups',None)
    check('regions' in maps and ('regions' in values or conversion is not None) and 'duration' in maps,
          NO_CONQUEST if getattr(files,'mods',None) else 'Campaign rules must define regions, matchups and operation sizes.')
    pools=_region_maps(maps['regions'],values)
    check(any(pools.values()),'No declared campaign missions match GameModes. Check the capture-the-flag or custom campaign rules.')
    regions={}
    player_sides={}
    def playable(side):
        # Some conversions list unfinished factions with only stage and
        # defence upgrades. AI opponents can have a separate unit pool.
        if conversion is not None or not getattr(files,'mods',None):
            return True
        if side not in player_sides:
            _,nodes=research_grid(files,side)
            player_sides[side]=any(k!='conquest_blank' and not v.get('upgrade')
                                   for k,v in nodes.items())
        return player_sides[side]
    def matchups():
        if conversion is not None:
            yield from conversion.items()
            return
        for name,body in sections(values['regions']):
            allowed=re.search(r'\{\s*AvailableMatchups\s+([^}]*)\}',body,re.I)
            if allowed:
                yield name,re.findall(r'"\s*([a-z0-9_-]+)\s+([a-z0-9_-]+)\s*"',allowed[1].lower())
    for name,options in matchups():
        if not pools.get(name) or not re.fullmatch('[a-z0-9_-]+',name):
            continue
        pairs=[(a,b) for a,b in options
               if a!=b and installed_side(files,a) and installed_side(files,b,enemy=True)
               and playable(a)]
        if pairs:
            regions[name]=list(dict.fromkeys(pairs))
    sizes={}
    definitions=dict(sections(maps['duration']))
    for i,title in enumerate(SIZES):
        body=definitions.get(title.lower().replace(' ',''))
        if body:
            sizes[title]=(str(i),body)
    check(regions and sizes,'No playable campaign regions or operation sizes in these rules.')
    return regions,sizes,pools


class Mission(NamedTuple):
    path: str
    landscape: str
    texmod: str
    size: str
    selection: int


def map_assets(files):
    """Index map metadata, mission presence and artwork once per mounted stack."""
    if hasattr(files,'_map_assets'):
        return files._map_assets
    assets={}
    def register(key,record):
        if key.startswith('map/multi/') and (key.endswith(('.mi','.info')) or
                key.rsplit('/',1)[-1].split('.')[0] in ('preview','minimap','header')):
            if record is None:
                assets.pop(key,None)
            else:
                assets[key]=record

    for index,root in enumerate(files.layers):
        if index:
            info=root.parent/'mod.info'
            if info.is_file():
                raw=info.read_text('utf-8-sig',errors='replace').lower().replace('\\','/')
                for mask in re.findall(r'\{\s*delete\s+"resource/([^"]+)"\s*\}',re.sub(r';[^\r\n]*','',raw)):
                    if mask.endswith('/'):
                        assets={k:v for k,v in assets.items() if not k.startswith(mask)}
                    else:
                        assets.pop(mask,None)
        packs=([root/'map/multi.pak',*sorted(root.glob('*dlc*.pak'))] if not index else
               sorted([*root.glob('*.pak'),*(root/'map').rglob('*.pak')]))
        for pak in packs:
            if not pak.is_file():
                continue
            mount=pak.parent.relative_to(root).as_posix().lower()
            with ZipFile(pak) as z:
                for entry in z.infolist():
                    key=entry.filename.lower().replace('\\','/').lstrip('/')
                    if mount!='.' and not key.startswith('map/'):
                        key='map/'+key if key.startswith('multi/') else mount+'/'+key
                    if not entry.is_dir():
                        register(key,(index,pak,entry.filename,entry.CRC) if entry.file_size else None)
        for path in sorted((root/'map/multi').rglob('*')):
            if path.is_file():
                record=(index,path,None,None) if path.stat().st_size else None
                register(path.relative_to(root).as_posix().lower(),record)
    files._map_assets=assets
    return assets


def read_asset(record):
    _,path,entry,_=record
    if entry is None:
        return path.read_bytes()
    with ZipFile(path) as z:
        return z.read(entry)


def _metadata(path,data):
    text=re.sub(r';[^\r\n]*','',data.decode('latin1'))
    def field(name,default=''):
        match=re.search(r'\{\s*'+name+r'\s+"?([\w-]+)"?\s*\}',text,re.I)
        return match[1].lower() if match else default
    selection=field('mapselection','1')
    if not selection.isdecimal():
        return None
    if path.count(':')==2:
        size=path.rsplit(':',1)[1]
    else:
        players=field('maxplayers','8')
        if not players.isdecimal() or int(players)<2 or int(players)%2:
            return None
        team=int(players)//2
        size=f'{team}x{team}'
    return Mission(path,field('landscape'),field('texmod'),size,int(selection))


def missions(files,pool,size=None):
    """Resolve only configured Conquest missions. Never synthesize a mission from MP."""
    assets=map_assets(files)
    choices=[]
    cache=files.__dict__.setdefault('_map_metadata',{})
    eligible=None
    if size:
        rules=DC+'duration_'+size.lower().replace(' ','_')+'.set'
        if rules in files.files:
            schedule=re.search(r'\{\s*MapSelection\s+"([^"]+)"',files.text(rules),re.I)
            if schedule:
                start=re.search(r'(?:^|\s)0:(\d+)(?:-(\d+))?(?=\s|$)',schedule[1])
                if start:
                    eligible=range(int(start[1]),int(start[2] or start[1])+1)
    missing=defaultdict(list)
    for path in pool:
        folder,mode,*_=path.split(':')
        stem='map/'+folder+'/'+mode
        if stem+'.info' not in assets or stem+'.mi' not in assets:
            continue
        if path not in cache:
            # Nonstandard names need evidence of a DCG script, even when
            # GameModes accidentally lists a multiplayer mode.
            if not mode.startswith('campaign_'):
                source=re.sub(rb';[^\r\n]*',b'',read_asset(assets[stem+'.mi']))
                if not re.search(rb'\(\s*include\s+"(?:[^"]*[/\\])?dcg_script\.inc"\s*\)',source,re.I):
                    cache[path]=None
                    continue
            _,pak,entry,_=assets[stem+'.info']
            if entry is None:
                cache[path]=_metadata(path,pak.read_bytes())
            else:
                missing[pak].append((path,entry))
    for pak,items in missing.items():
        with ZipFile(pak) as z:
            for path,entry in items:
                cache[path]=_metadata(path,z.read(entry))
    for path in pool:
        item=cache.get(path)
        if item and (eligible is None or item.selection in eligible):
            choices.append(item)
    return choices


def strategic_options(files,tier):
    key=DC+'resources_'+tier+'.set'
    rules=dict(sections(files.text(key))) if key in files.files else {}
    if len(rules)==1 and next(iter(rules)) not in ('riskfactor','resources'):
        rules=dict(sections(next(iter(rules.values()))))
    risks=dict(sections(rules.get('riskfactor','')))
    resources=dict(sections(rules['resources'])) if 'resources' in rules else rules
    rewards={}
    for currency,body in resources.items():
        if currency not in ('mp','ap','sp','rp') and not re.search(r'\{\s*StartVal\s+',body,re.I):
            continue
        fields=dict(sections(body))
        rewards.update(sections(fields.get('maprewards','')))
    for token in (*risks,*rewards):
        check(re.fullmatch(r'[a-z0-9_-]+',token),'Invalid campaign risk or reward name.')
    return list(risks) or ['""'],list(rewards) or ['none']


def generate(files,region,size,army,enemy,seed,*,tier='standard',mission=None):
    regions,sizes,pools=settings(files)
    check((army,enemy) in regions.get(region,()),'Select an available faction pairing for this region.')
    check(size in sizes,'Operation size unavailable.')
    duration,body=sizes[size]
    fields=dict(sections(body))
    check(all(key in fields for key in ('enablecount','initiallyconqueredcolumns','landscape')),
          'Incomplete campaign layout for '+size)
    counts=list(map(int,fields['enablecount'].split()))
    conquered=int(fields['initiallyconqueredcolumns'])
    check(0<=conquered<len(counts),'Unsupported number of starting columns.')
    rng=random.Random(int(seed))
    terrain={}
    columns=defaultdict(list)
    for key,value in sections(fields['landscape']):
        check(value.strip(),'Missing campaign terrain for '+key)
        terrain[key]=value.split()[0].strip('"')
        if re.fullmatch(r'point_\d+_\d+',key):
            columns[int(key.split('_')[1])].append(key)
    check('hq_a' in terrain and 'hq_b' in terrain,'Missing campaign headquarters for '+size)
    lanes=[['hq_a']]
    for i,n in enumerate(counts,1):
        check(0<n<=len(columns[i]),'Invalid map layout for '+size)
        lanes.append(sorted(rng.sample(columns[i],n)))
    lanes.append(['hq_b'])
    links=defaultdict(list)
    # Connect overlapping rows across neighbouring columns in both directions.
    for left,right in zip(lanes,lanes[1:]):
        for i,a in enumerate(left):
            for j,b in enumerate(right):
                if i*len(right)<(j+1)*len(left) and j*len(left)<(i+1)*len(right):
                    links[a].append(b)
                    links[b].append(a)
    pool=missions(files,pools[region],size)
    check(pool,'No installed missions found for this region and duration.')
    chosen=next((item for item in pool if item.path==mission),None)
    check(mission is None or chosen,'Selected mission is unavailable for this campaign.')
    first=lanes[conquered+1][0]
    risks,rewards=strategic_options(files,tier)
    rng.shuffle(risks)
    rng.shuffle(rewards)
    rng.shuffle(pool)
    available=pool.copy()
    if chosen:
        available.remove(chosen)
    records=[]
    for col,lane in enumerate(lanes):
        for i,key in enumerate(lane):
            land=terrain[key].lower()
            if key==first and chosen:
                item=chosen
            else:
                if not available:
                    available=pool.copy()
                pos=next((j for j,m in enumerate(available) if m.landscape==land),0)
                item=available.pop(pos)
            folder,mode,*_=item.path.split(':')
            risk,reward=('""','none')
            if col==conquered+1:
                risk,reward=risks[i%len(risks)],rewards[i%len(rewards)]
            adjacent=' '.join('"'+edge+'"' for edge in links[key])
            point=dict(name=key,landscape=item.landscape or land,gamemode=mode,
                       ownerTeam='a' if col<=conquered else 'b',adjacentMaps='{'+adjacent+'}',
                       risk=risk,reward=reward,map=f'"{folder}:{mode}:{item.size}"')
            if item.texmod:
                point['texmod']=item.texmod
            records.append('{'+''.join('\r\n\t\t\t{'+k+' '+v+'}' for k,v in point.items())+'\r\n\t\t}')
    return dict(duration=duration,region=region,selectedMapPoint=first,
                mapPoints='\r\n\t\t'.join(records))
