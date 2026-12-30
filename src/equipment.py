"""Read weapon values and their inherited tables from the active conquest layers."""
import re
from functools import lru_cache
from pathlib import PurePosixPath
import numpy as np

GROUPS=('Damage Table','Range Accuracy','Burst Accuracy')


def table(text,key):
    match=re.search(r'\{'+key+r'\s+((?:\{\s*[\d.]+\s+[\d.]+\s*\}\s*)+)\}',text,re.I)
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
        params=dict(re.findall(r'(\w+)\(([\d.]+)\)',m[2]))
        if 'args' in m[2]:
            params.update({str(i):v for i,v in enumerate(m[2].partition('args')[2].split())})
        body=re.sub(r'%(\w+)',lambda v:params.get(v[1],v[0]),body)
        body=re.sub(r'\(\*\s*([\d.]+)\s+([\d.]+)\)',lambda v:str(float(v[1])*float(v[2])),body)
        return expand(body,definitions,depth+1)
    return re.sub(r'\("([^"]+)"((?:[^()]|\([^()]*\))*)\)',replace,text)


class Equipment:
    def __init__(self,files,names):
        self.files=files
        self.names=names
        self.paths={}
        for p in sorted(files.files,key=lambda k:files.files[k][0]):
            if p.startswith('set/stuff/'):
                self.paths[p.rsplit('/',1)[-1]]=p
        self.details=lru_cache(128)(self.details)

    def read(self,path):
        if path not in self.files.files:
            return ''
        return re.sub(r';[^\n]*','',self.files.read(path).decode('latin1'))

    def details(self,item):
        path=self.paths.get(item,'')
        folder=str(PurePosixPath(path).parent)
        raw=self.read(path)
        hierarchy=[raw]
        for _ in range(5):
            parent=re.search(r'\{from\s+"pattern ([^"]+)"',hierarchy[0])
            if not parent:
                break
            data=self.read(self.paths.get(parent[1]+'.pattern',''))
            if not data or data in hierarchy:
                break
            hierarchy.insert(0,data)
        presets=self.read('set/small_firearms_accuracy.inc')+'\n'+self.read(folder+'/.presets')
        definitions=dict(re.findall(r'\(define\s+"([^"]+)"(.*?)^\s*\)',presets,re.M|re.S))
        text=expand('\n'.join(hierarchy),definitions)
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
        distance=number(r'\{range\s+(\d+\.?\d*)')
        mass=number(r'\{mass\s+(\d+\.?\d*)')
        reload_time=number(r'\{rechargeTime\s+(\d+\.?\d*)') or number(r'seconds\((\d+\.?\d*)')
        ammo,count=last(r'\{filling\s+"ammo ([^"]+)"\s+(\d+)',('',''))
        rows=[]
        if ammo:
            rows.append(('Calibre',self.names.get(ammo,ammo.replace('_',' ')),''))
        elif calibre:=last(r'\{calibre\s+([\d.]+)'):
            rows.append(('Calibre',calibre+' mm',''))
        for name,v,fmt in [('Rate of Fire',rpm,'{:.0f} RPM'),('Muzzle Speed',speed,'{:g} m/s'),
                           ('Health Damage',damage,'{:.1f} HP'),('DPS',rpm*damage/60 if rpm and damage else None,'{:.0f} HP'),
                           ('Magazine Size',count,'{}'),('Reload Time',reload_time,'{:.0f} s'),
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
