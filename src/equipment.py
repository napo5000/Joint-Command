"""Read weapon values and their inherited tables from the active conquest layers."""
import re
from functools import lru_cache
from pathlib import PurePosixPath
import numpy as np
from specifications import Stuff, includes, preset_reader, substitute

GROUPS=('Damage Table','Range Accuracy','Burst Accuracy')


def table(text,key):
    matches=list(re.finditer(r'\{'+key+r'\s+((?:\{\s*[\d.]+\s+[\d.]+\s*\}\s*)+)\}',text,re.I))
    match=matches[-1] if matches else None
    return [(float(x),float(y)) for x,y in re.findall(r'\{\s*([\d.]+)\s+([\d.]+)\s*\}',match[1])] if match else []


def sample(points,distances):
    x,y=zip(*sorted(points))
    return np.interp(distances,x,y)


def expand(text,definitions,depth=0):
    """Expand named small-arms presets without evaluating arbitrary expressions."""
    if depth>=6:
        return text
    def replace(m):
        body=definitions.get(m[1])
        if not body:
            return m[0]
        body=substitute(body,m[2])
        body=re.sub(r'\(\*\s*([\d.]+)\s+([\d.]+)\)',lambda v:str(float(v[1])*float(v[2])),body)
        return expand(body,definitions,depth+1)
    return re.sub(r'\("([^"]+)"((?:[^()]|\([^()]*\))*)\)',replace,text)


def multiplayer(text):
    """Remove single-player overrides, including nested macro calls."""
    start=depth=0
    parts=[]
    for token in re.finditer(r'\(mod\s+not\s+"mp"|"(?:[^"\\]|\\.)*"|[()]',text,re.I):
        if not depth:
            if len(token[0])>1 and token[0].startswith('('):
                parts.append(text[start:token.start()])
                depth=1
        elif token[0].startswith('('):
            depth+=1
        elif token[0]==')':
            depth-=1
            if not depth:
                start=token.end()
    return ''.join(parts)+text[start:]


class Equipment(Stuff):
    def __init__(self,files,names):
        super().__init__(files)
        self.names=names
        self.definitions=preset_reader(files)
        self.details=lru_cache(128)(self.details)
        self.entity=lru_cache(256)(self.entity)

    def entity(self,item):
        """Stuff IDs identify inventory entries, while entity IDs identify their models."""
        for raw in self.hierarchy(item):
            names=re.findall(r'\{entity\s+"([^"]+)"',raw,re.I)
            if names:
                return names[-1].lower()
        return self.item_key(item)

    def details(self,item):
        blocks=[]
        for path,raw in reversed(list(self.sources(item))):
            # A variant may inherit from another weapon family with different
            # definitions for the same macro name.
            folder=str(PurePosixPath(path).parent)
            definitions=self.definitions('set/small_firearms_accuracy.inc')|self.definitions(folder+'/.presets')
            for target in includes(raw,path):
                definitions.update(self.definitions(target))
            blocks.append(expand(raw,definitions))
        text=multiplayer('\n'.join(blocks))
        def last(pattern,default=''):
            matches=re.findall(pattern,text,re.I)
            return matches[-1] if matches else default
        def number(pattern):
            v=last(pattern)
            return float(v) if v else None
        rpm=number(r'\{recoveryTime\s+\(/\s*60\s+(\d+\.?\d*)')
        if rpm is None:
            period=number(r'\{recoveryTime\s+(\d+\.?\d*)')
            rpm=60/period if period else number(r'rpm\((\d+\.?\d*)')
        speed=number(r'\{speed\s+(\d+\.?\d*)') or number(r'mps\((\d+\.?\d*)')
        damage=number(r'(?:\{healthDamage\s+|"human health"\s+damage\()(\d+\.?\d*)')
        distance=number(r'\{(?:range|maxRange)\s+(\d+\.?\d*)')
        mass=number(r'\{mass\s+(\d+\.?\d*)')
        reload_time=number(r'\{rechargeTime\s+(\d+\.?\d*)') or number(r'seconds\((\d+\.?\d*)')
        ammo,count=last(r'\{filling\s+"([^"]+)"(?:\s+(\d+))?',('',''))
        rows=[]
        # Some non-firearms use a bullet pattern for their animation and targeting.
        # Its dummy ammunition and long-distance spread aren't usable weapon stats.
        if (re.search(r'\{tag\s+"[^"]*\bmelee_type\b',text,re.I) or
                count=='0' and re.search(r'\{tag\s+"[^"]*\bfield_glass\b',text,re.I)):
            for label,value,unit in [('Maximum Range',distance,'m'),('Weight',mass,'kg')]:
                if value:
                    rows.append((label,f'{value:g} {unit}',''))
            if rows:
                return rows,{}
        if re.match(r'\s*\{item\b',text,re.I) and ammo:
            rows.append(('Contents',self.names.get(ammo,ammo.replace('_',' '))+' × '+count,''))
            ammo=count=''
        ammo=ammo.removeprefix('ammo ').removesuffix(' ammo')
        if ammo:
            rows.append(('Calibre',self.names.get(ammo,ammo.replace('_',' ')),''))
        elif calibre:=last(r'\{calibre\s+([\d.]+)'):
            rows.append(('Calibre',calibre+' mm',''))
        for name,v,fmt in [('Rate of Fire',rpm,'{:.0f} RPM'),('Muzzle Speed',speed,'{:g} m/s'),
                           ('Health Damage',damage,'{:.1f} HP'),('DPS',rpm*damage/60 if rpm and damage else None,'{:.0f} HP'),
                           ('Magazine Size',count,'{}'),('Reload Time',reload_time,'{:g} s' if reload_time and reload_time<1 else '{:.0f} s'),
                           ('Maximum Range',distance,'{:g} m'),('Weight',mass,'{:.1f} kg')]:
            if v:
                rows.append((name,fmt.format(v),''))
        ranges=(25,50,100)
        def columns(title,values,fmt):
            return ('  '+title,tuple(fmt.format(v) for v in values),'')
        header=columns('Distance',ranges,'{} m')
        groups={}
        pen=table(text,'projectileDamageTable')
        curve=last(r'\{curve\s+"([^"]+)"')
        falloff=table(self.read('set/ballistics.set'),'curve\\s+"'+re.escape(curve)+'"') if curve else []
        if pen or falloff and damage and distance:
            group=groups[GROUPS[0]]=[header]
            if pen:
                group.append(columns('Penetration',sample(pen,ranges),'{:.0f} mm'))
            if falloff and damage and distance:
                group.append(columns('Health Damage',damage*sample(falloff,np.array(ranges)/distance),'{:.0f} HP'))
        spread=table(text,'radiusTable')
        if spread:
            groups[GROUPS[1]]=[header,columns('Spread',sample(spread,ranges),'{:.2f} m')]
        burst=last(r'\{BurstAccuracy\s+([\d.\s]+)\}')
        if burst:
            vals=[float(x) for x in burst.split()][:7:2]
            if len(vals)>1 and min(vals)>0:
                groups[GROUPS[2]]=[columns('Bullet',range(1,len(vals)*2,2),'{}'),
                                   columns('Spread',[10000/x for x in vals],'{:.0f}%')]
        if not rows:
            rows.append(('Equipment',self.names.get(item,item.replace('_',' ')),''))
        return rows,groups

    def rows(self,item,collapsed):
        base,groups=self.details(item)
        result=list(base)
        for name,rows in groups.items():
            result.append((name,'',''))
            if name not in collapsed:
                result.extend(rows)
        return result
