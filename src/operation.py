"""Read region matchups and operation layouts from the active GOH data layers."""
from collections import defaultdict
import random
import re
from zipfile import ZipFile

from catalog import DC
from conquest import blocks,check

SIZES=('Short','Normal','Long','Very Long','Unlimited')


def active_mods(home,profile):
    """Only use the selected profile's mounted layers, in game order."""
    folder=home/'profiles'/profile
    for name in ('options.set','settings.set'):
        path=folder/name
        if path.is_file():
            data=re.sub(r';[^\n]*','',path.read_text(encoding='utf-8-sig',errors='replace'))
            match=re.search(r'\{mods\b([^{}]*)\}',data,re.I)
            if match:
                return ' '.join(re.findall(r'"[^"]+"',match[1])) or None

    # GOH logs discovery and deactivation for every subscription. Neither
    # indicates a mount. Only replay the latest application for this profile.
    log=home/'log/game.log'
    if not log.is_file():
        return None
    selected=False
    active={}
    with log.open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            loaded=re.search(r'Loading profile (\d+) from file',line)
            if loaded:
                selected=loaded[1]==profile
                if not selected:
                    active.clear()
            if not selected or 'Mod: ' not in line:
                continue
            event=line.partition('Mod: ')[2].strip()
            if event in ('applying mods','applying new mods'):
                active.clear()
            elif event.startswith('activate mod '):
                key=event.removeprefix('activate mod ').strip('"')
                check(re.fullmatch(r'[^"{}\\/:]+(?::\d+)?',key),'Invalid active mod name.')
                active[key.partition(':')[0].lower()]=key if ':' in key else key+':0'
            elif event.startswith('disable mod '):
                active.pop(event.removeprefix('disable mod ').lower(),None)
    return ' '.join(f'"{name}"' for name in active.values()) or None


def sections(data):
    for block in blocks('{root '+data+'}','root'):
        name=block[1:].split(None,1)[0]
        yield name.lower(),block[1+len(name):-1]


def settings(files):
    maps=dict(sections(files.text(DC+'map_points.set')))
    values=dict(sections(files.text(DC+'values.set')))
    pools={name:list(dict.fromkeys(re.findall(r'\{\s*"(multi/[^"]+:campaign_capture_the_flag)"',body,re.I)))
           for name,body in sections(maps['regions'])}
    regions={}
    for name,body in sections(values['regions']):
        allowed=re.search(r'\{AvailableMatchups\s+([^}]*)\}',body,re.I)
        if not allowed or not pools.get(name):
            continue
        pairs=[(a,b) for a,b in re.findall(r'"(\w+)\s+(\w+)"',allowed[1].lower())
               if a!=b and all(DC+'unit_research_'+code+'.set' in files.files for code in (a,b))]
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


def missions(files,pool):
    """Read landscape and texture metadata for each configured mission."""
    keys={s.lower().replace(':','/')+'.info':s for s in pool}
    choices={}
    def add(key,data):
        text=re.sub(r';[^\r\n]*','',data.decode('latin1'))
        land=re.search(r'\{landscape\s+"?(\w+)',text,re.I)
        tex=re.search(r'\{texmod\s+"?(\w+)',text,re.I)
        choices[key]=(keys[key],land[1].lower() if land else '',tex[1].lower() if tex else '')
    for index,root in enumerate(files.layers):
        packs=([root/'map/multi.pak',*sorted(root.glob('*dlc*.pak'))] if not index else
               [*sorted(root.glob('*.pak')),*sorted((root/'map').glob('*.pak'))])
        for pak in packs:
            if not pak.is_file():
                continue
            with ZipFile(pak) as z:
                for path in z.namelist():
                    key=path.lower().replace('\\','/').removeprefix('map/')
                    if key in keys:
                        add(key,z.read(path))
        if index:
            for key in keys:
                path=root/'map'/key
                if path.is_file():
                    add(key,path.read_bytes())
    check(choices,'No installed missions found for this region.')
    return list(choices.values())


def generate(files,region,size,army,enemy,seed):
    regions,sizes,pools=settings(files)
    check((army,enemy) in regions.get(region,()),'Select an available faction pairing for this region.')
    check(size in sizes,'Operation size unavailable.')
    duration,body=sizes[size]
    fields=dict(sections(body))
    counts=list(map(int,fields['enablecount'].split()))
    conquered=int(fields['initiallyconqueredcolumns'])
    check(0<=conquered<len(counts),'Unsupported number of starting columns.')
    rng=random.Random(int(seed))
    terrain={}
    columns=defaultdict(list)
    for key,value in sections(fields['landscape']):
        terrain[key]=value.split()[0].strip('"')
        if re.fullmatch(r'point_\d+_\d+',key):
            columns[int(key.split('_')[1])].append(key)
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
    pool=missions(files,pools[region])
    rng.shuffle(pool)
    available=pool.copy()
    records=[]
    for col,lane in enumerate(lanes):
        for i,key in enumerate(lane):
            if not available:
                available=pool.copy()
            land=terrain[key]
            pos=next((j for j,item in enumerate(available) if item[1]==land),0)
            path,_,tex=available.pop(pos)
            risk,reward=('""','none')
            if col==conquered+1:
                risk,reward=[('low','airfield'),('standard','bonus')][i%2]
            adjacent=' '.join('"'+edge+'"' for edge in links[key])
            point=dict(name=key,landscape=land,gamemode='campaign_capture_the_flag',
                       ownerTeam='a' if col<=conquered else 'b',adjacentMaps='{'+adjacent+'}',
                       risk=risk,reward=reward,map='"'+path+':4x4"')
            if tex:
                point['texmod']=tex
            records.append('{'+''.join('\r\n\t\t\t{'+k+' '+v+'}' for k,v in point.items())+'\r\n\t\t}')
    return dict(duration=duration,region=region,selectedMapPoint=lanes[conquered+1][0],
                mapPoints='\r\n\t\t'.join(records))
