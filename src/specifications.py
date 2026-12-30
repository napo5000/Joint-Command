"""Resolve soldier perk presets and standing accuracy from the active asset layers."""
import posixpath
import re
from functools import lru_cache

SKILLS={'rocketlauncher':('RPG','rpg'),'rifle':('Rifle','rifle'),'smg':('SMG','smg'),
        'pistol':('Pistol','pistol'),'mgun':('MG','mgun'),'mgun_light':('LMG','mgun_light'),
        'tank_gun':('Tank gun','tank_gun'),'melee':('Melee','melee')}
WEAPONS={'binocular':'Binoculars','mp40_unfolded':'MP 40','mp40_folded':'MP 40 (Folded)',
         'k98':'Karabiner 98k','luger':'Luger LP08'}


def inventory_items(text):
    return re.findall(r'\{item\s+"([^"]+)"([^{}]*)',re.sub(r';[^\r\n]*','',text),re.I)


def loaded(attrs):
    return bool(re.search(r'\b(?:filled|filling)\b',attrs,re.I))


def preset_blocks(text):
    """Read whole perk definitions, including inline and nested mod blocks."""
    depth=0
    for token in re.finditer(r'\(define\s+"([^"]+)"|"(?:[^"\\]|\\.)*"|[()]',text):
        if not depth:
            if token[1]:
                name,start,opening=token[1],token.end(),token.start()
                depth=1
        elif token[0].startswith('('):
            depth+=1
        elif token[0]==')':
            depth-=1
            if not depth:
                yield name,text[start:token.start()],opening,token.end()


def _presets(text):
    for name,body,_,_ in preset_blocks(text):
        yield name,body


def preset_reader(files):
    """Resolve includes within the active virtual files, scoped to each caller."""
    @lru_cache(128)
    def definitions(path):
        result={}
        seen=set()
        def visit(key):
            if key in seen or key not in files.files or len(seen)>=64:
                return
            seen.add(key)
            text=re.sub(r';[^\r\n]*','',files.read(key).decode('latin1'))
            for target in includes(text,key):
                visit(target)
            result.update(_presets(text))
        visit(path)
        return result
    return definitions


def includes(text,path):
    for name in re.findall(r'\(\s*include\s+"([^"]+)"\s*\)',text,re.I):
        ref=name.lower().replace('\\','/')
        yield posixpath.normpath(posixpath.join(posixpath.dirname(path),ref)).lstrip('/')


def breed_source(data,breed):
    """Keep relative perk references scoped to this breed after selection."""
    def absolute(match):
        target=next(includes(match[0],breed))
        return '(include "/'+target+'")'
    return re.sub(r'\(\s*include\s+"[^"]+"\s*\)',absolute,data,flags=re.I)


def substitute(body,args):
    params=dict(re.findall(r'(\w+)\(\s*([-\w.%+]+)\s*\)',args))
    if args.strip().startswith('args '):
        params.update({str(i):v for i,v in enumerate(args.split()[1:])})
    return re.sub(r'%(\w+)',lambda m:params.get(m[1],m[0]),body)


class Stuff:
    """Shared inventory lookup for soldier loadouts and equipment details."""
    def __init__(self,files):
        self.files=files
        self.paths={}
        for p in sorted((k for k in files.files if k.startswith('set/stuff/')),key=lambda k:files.files[k][0]):
            self.paths[p.rsplit('/',1)[-1].removesuffix('.weapon')]=p

    def read(self,path):
        if path not in self.files.files:
            return ''
        return re.sub(r';[^\r\n]*','',self.files.read(path).decode('latin1').replace('\r','\n'))

    @staticmethod
    def item_key(item):
        # The type token can precede or follow an inventory ID.
        return ' '.join(word for word in item.lower().split() if word!='weapon')

    def sources(self,item):
        key=self.item_key(item)
        visited=set()
        while key in self.paths and key not in visited and len(visited)<16:
            visited.add(key)
            raw=self.read(self.paths[key])
            yield self.paths[key],raw
            parent=re.search(r'\{from\s+"([^"]+)"',raw,re.I)
            if not parent:
                break
            name=parent[1].lower()
            key=name[8:]+'.pattern' if name.startswith('pattern ') else self.item_key(name)
            if key not in self.paths and key+'.pattern' in self.paths:
                key+='.pattern'

    def hierarchy(self,item):
        for _,raw in self.sources(item):
            yield raw

class SoldierStats:
    def __init__(self,files):
        from vehicle_stats import VehicleStats
        self.presets={}
        self.definitions=preset_reader(files)
        self.names=files.names() if hasattr(files,'names') else {}
        self.vehicle_rows=VehicleStats(files,self.names).rows
        self.accuracy={}
        self.melee={}
        self.skills=SKILLS.copy()
        self.factors={}
        self.stuff=Stuff(files)
        self.weapon_type=lru_cache(256)(self.weapon_type)
        for stat in ('health','stamina','health_regeneration','stamina_regeneration'):
            path='set/ability/'+stat+'.set'
            if path in files.files:
                text=re.sub(r';[^\r\n]*','',files.read(path).decode('latin1'))
                definitions=self.definitions(path)
                for name in re.findall(r'\("([^"]+)"\)',text):
                    text+='\n'+definitions.get(name,'')
                for level,factor in re.findall(r'\{level\s+"([^"]+)"\s+(\d+\.?\d*)\s*\}',text):
                    self.factors[stat,level]=float(factor)
        for path in sorted((p for p in files.files if p.startswith(('set/breed/presets/perks/','set/ability/'))),
                           key=lambda p:files.files[p][0]):
            if path.startswith('set/breed/presets/perks/') and path.endswith('.inc'):
                text=re.sub(r';[^\r\n]*','',files.read(path).decode('latin1').replace('\r','\n'))
                self.presets.update(_presets(text))
            if path=='set/ability/melee.set' or path.startswith('set/ability/skill_') and path.endswith('.set'):
                name=posixpath.basename(path)[:-4].removeprefix('skill_')
                text=re.sub(r';[^\r\n]*','',files.read(path).decode('latin1'))
                definitions=self.definitions(path)
                text=re.sub(r'\("([^"]+)"\s*\)',lambda m:definitions.get(m[1],m[0]),text)
                if name not in {skill for _,skill in self.skills.values()}:
                    self.skills[name]=(name.replace('_',' ').title(),name)
                for section in re.split(r'\{level\s+',text)[1:]:
                    if name=='melee' and (level:=re.match(r'"lvl_(\d+)"',section)):
                        self.melee[level[1]]=dict(re.findall(r'\{(agility|strength)\s+(\d+\.?\d*)',section))
                    m=re.search(r'"lvl_([\w.-]+)".*?\{(?:stand|vehicle)\s+\{accuracy\s+(\d+\.?\d*)',section,re.S)
                    if m:
                        self.accuracy[name,m[1]]=f'{float(m[2]):.2f}'

    def weapon_type(self,item):
        # A filled supply is still an item. Unloaded weapons may inherit their tag.
        for raw in self.stuff.hierarchy(item):
            if re.match(r'\s*\{item\b',raw,re.I):
                return False
            if re.search(r'\{(?:weapon\w*\b|tag\s+"[^"]*\bweapon\b)',raw,re.I):
                return True
        return None

    def breed_presets(self,data):
        presets=self.presets
        for path in includes(data,'set/breed/'):
            if local:=self.definitions(path):
                presets=presets|local
        return presets

    def values(self,data):
        presets=self.breed_presets(data)
        result={}
        remaining=128
        def visit(block,stack=()):
            nonlocal remaining
            remaining-=1
            if re.search(r'\{\s*"stealth"\s*\}',block):
                result['stealth']=True
            for match in re.finditer(r'\("([^"]+)"((?:[^()]|\([^()]*\))*)\)|\{"([^"]+)"\s+"?([\w.%+-]+)|\{mechanic\s+factor\s+([\d.]+)',block):
                preset,args,key,value,mechanic=match.groups()
                if preset in presets and preset not in stack and len(stack)<16 and remaining:
                    visit(substitute(presets[preset],args),stack+(preset,))
                elif key and '%' not in value.rstrip('%'):
                    result[key]=value
                elif mechanic:
                    result['mechanic']=mechanic
        visit(data)
        return result

    def veterancy(self,data,saved=''):
        # The breed selects a table. The save holds this particular
        # soldier's earned rank and cumulative score, independently of gear.
        rank=re.search(r'\{Veterancy\s+(\d+)\s*\}',saved,re.I)
        score=re.search(r'\{Score\s+(\d+(?:\.\d+)?)\s*\}',saved,re.I)
        block=re.search(r'\{veterancy\b([^{}]*)\}',data,re.I)
        source=block[1] if block else data
        tables={}
        presets=self.breed_presets(data)
        seen=set()
        def collect(text):
            for name,args in re.findall(r'\("([^"]+)"(?:\s+args\s+([-\d.\s]+))?\)',text):
                if name in ('vet','vet_mp') and args:
                    tables[name]=args
                elif name in presets and name not in seen and len(seen)<32:
                    seen.add(name)
                    collect(presets[name])
        collect(source)
        levels=tables.get('vet_mp',tables.get('vet','')).split()
        base=re.search(r'veterancy_lvl_(\d+)',source)
        if not all(re.fullmatch(r'-?\d+(?:\.\d+)?',n) for n in levels):
            levels=[]
        if rank:
            level=int(rank[1])
        elif base:
            level=int(base[1])
        elif levels:
            level=next((i for i,n in enumerate(levels) if float(n)>0),len(levels))
        else:
            return ''
        if rank and not score:
            return str(level)
        xp=float(score[1]) if score else 0.0
        shown=score[1] if score and '.' in score[1] else f'{xp:.1f}'
        if level<len(levels) and xp<float(levels[level]):
            target=levels[level] if '.' in levels[level] else levels[level]+'.0'
            return f'{level} ({shown} / {target} XP)'
        return f'{level} ({shown} XP)' if score else str(level)

    def rows(self,data,inventory,collapsed,dead=False,saved=''):
        values=self.values(data)
        def percent(key,base):
            val=values.get(key,'')
            if (key,val) in self.factors:
                return base*self.factors[key,val]
            return base*float(val[:-1])/100 if re.fullmatch(r'\d+\.?\d*%',val) else None
        def fmt(value,form):
            return format(value,form) if value is not None else '—'
        rows=[('Appearance','Automatic (based on battle location)','')]
        level=self.veterancy(data,saved)
        if level and not dead:
            rows.append(('Veterancy',level,''))
        if dead:
            rows.append(('Status','Missing',''))
        rows.append(('Stats','Base','Regeneration'))
        if 'Stats' not in collapsed:
            # Base factors calibrated against the supplied German tier 2 and 3 views.
            rows.extend([('  HP',fmt(percent('health',200),'.0f'),fmt(percent('health_regeneration',1),'.1f')),
                         ('  Stamina',fmt(percent('stamina',100),'.0f'),fmt(percent('stamina_regeneration',3),'.1f')),
                         ('  Speed',values.get('speed','—'),'')])
        gear=inventory_items(inventory)
        defaults={name for name,attrs in inventory_items(data) if loaded(attrs)}
        weapons=[]
        for name,attrs in gear:
            kind=self.weapon_type(name)
            if name in WEAPONS or kind or kind is None and (loaded(attrs) or name in defaults):
                weapons.append(name)
        def label(item):
            key=item.lower()
            bare=key.removeprefix('weapon ').removesuffix(' weapon').removeprefix('ammo ').removesuffix(' ammo')
            return self.names.get(key) or self.names.get(bare) or WEAPONS.get(key,item.replace('_',' '))
        for i,name in enumerate(weapons):
            rows.append(('Weapon'+(' '+str(i+1) if i else ''),label(name),''))
        rows.append(('Perks','',''))
        if 'Perks' not in collapsed:
            if 'mechanic' in values:
                rows.append(('  Mechanic','('+fmt(float(values['mechanic']),'.2f')+')',''))
            if 'personage' in values:
                rows.append(('  Personage','',''))
            if values.get('stealth'):
                rows.append(('  Stealth','',''))
            if 'medic' in values:
                rows.append(('  Medic','',''))
            if 'avoidance' in values:
                rows.append(('  Avoidance',values['avoidance'].removeprefix('lvl_'),''))
        rows.append(('Weapon Skills','Level','Accuracy'))
        if 'Weapon Skills' not in collapsed:
            for key,(title,skill) in self.skills.items():
                val=values.get(key,'')
                if val.startswith('lvl_'):
                    rows.append(('  '+title,val[4:],self.accuracy.get((skill,val[4:]),'—')))
                    if skill=='melee':
                        for stat,value in self.melee.get(val[4:],{}).items():
                            rows.append(('  Melee '+stat,value,''))
        rows.append(('Equipment','',''))
        if 'Equipment' not in collapsed:
            head=re.search(r'\{head\s+"?([\w.-]+)',data)
            if head:
                rows.append(('  Headgear',label(head[1]),''))
            for item,extra in gear:
                if item not in weapons:
                    qty=re.match(r'\s+(\d+)(?:\s|$)',extra)
                    rows.append(('  '+('Ammo' if 'ammo' in item.split() else 'Item'),label(item)+(' × '+qty[1] if qty else ''),''))
        return rows
