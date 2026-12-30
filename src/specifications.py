"""Resolve soldier perk presets and standing accuracy from the active asset layers."""
import re

SKILLS={'rocketlauncher':('RPG','rpg'),'rifle':('Rifle','rifle'),'smg':('SMG','smg'),
        'pistol':('Pistol','pistol'),'mgun':('MG','mgun'),'mgun_light':('LMG','mgun_light'),
        'tank_gun':('Tank gun','tank_gun')}
WEAPONS={'binocular':'Binoculars','mp40_unfolded':'MP 40','mp40_folded':'MP 40 (Folded)',
         'k98':'Karabiner 98k','luger':'Luger LP08'}


class SoldierStats:
    def __init__(self,files):
        self.presets={}
        self.accuracy={}
        for path in files.files:
            if path.startswith('set/breed/presets/perks/') and path.endswith('.inc'):
                text=re.sub(r';[^\n]*','',files.read(path).decode('latin1'))
                self.presets.update(re.findall(r'\(define\s+"([^"]+)"(.*?)^\s*\)',text,re.M|re.S))
            if path.startswith('set/ability/skill_') and path.endswith('.set'):
                name=path.split('skill_')[-1][:-4]
                text=files.read(path).decode('latin1')
                for section in text.split('{level ')[1:]:
                    m=re.search(r'"lvl_(\d+)".*?\{stand\s+\{accuracy\s+([\d.]+)',section,re.S)
                    if m:
                        self.accuracy[name,m[1]]=f'{float(m[2]):.2f}'

    def values(self,data):
        result={}
        seen=set()
        def visit(block):
            for match in re.finditer(r'\("([^"]+)"\)|\{"([^"]+)"\s+"?([\w.%+-]+)|\{mechanic\s+factor\s+([\d.]+)',block):
                preset,key,value,mechanic=match.groups()
                if preset and preset not in seen and preset in self.presets:
                    seen.add(preset)
                    visit(self.presets[preset])
                elif key:
                    result[key]=value
                elif mechanic:
                    result['mechanic']=mechanic
        visit(data)
        return result

    def rows(self,data,inventory,collapsed,dead=False):
        values=self.values(data)
        def percent(key,base):
            val=values.get(key,'')
            return base*float(val[:-1])/100 if re.fullmatch(r'[\d.]+%',val) else None
        def fmt(value,form):
            return format(value,form) if value is not None else '—'
        rows=[('Appearance','Automatic (based on battle location)','')]
        level=re.search(r'veterancy_lvl_(\d+)',data)
        if level:
            rows.append(('Veterancy',level[1]+(' (0.0 / 4.0 XP)' if level[1]=='0' and inventory==data else ''),''))
        if dead:
            rows.append(('Status','Missing',''))
        rows.append(('Stats','Base','Regeneration'))
        if 'Stats' not in collapsed:
            # Base factors calibrated against the supplied German tier 2 and 3 views.
            rows.extend([('  HP',fmt(percent('health',200),'.0f'),fmt(percent('health_regeneration',1),'.1f')),
                         ('  Stamina',fmt(percent('stamina',100),'.0f'),fmt(percent('stamina_regeneration',3),'.1f')),
                         ('  Speed',values.get('speed','—'),'')])
        gear=re.findall(r'\{item "([^"]+)"([^{}]*)',inventory)
        weapons=[name for name,attrs in gear if 'filled' in attrs or name in WEAPONS]
        for i,name in enumerate(weapons):
            rows.append(('Weapon'+(' '+str(i+1) if i else ''),WEAPONS.get(name,name.replace('_',' ')),''))
        rows.append(('Perks','',''))
        if 'Perks' not in collapsed:
            if 'mechanic' in values:
                rows.append(('  Mechanic','('+fmt(float(values['mechanic']),'.2f')+')',''))
            if 'personage' in values:
                rows.append(('  Personage','',''))
        rows.append(('Weapon Skills','Level','Accuracy'))
        if 'Weapon Skills' not in collapsed:
            for key,(title,skill) in SKILLS.items():
                val=values.get(key,'')
                if val.startswith('lvl_'):
                    rows.append(('  '+title,val[4:],self.accuracy.get((skill,val[4:]),'—')))
        rows.append(('Equipment','',''))
        if 'Equipment' not in collapsed:
            head=re.search(r'\{head\s+"?([\w.-]+)',data)
            if head:
                rows.append(('  Headgear',head[1].replace('_',' '),''))
            for item,extra in gear:
                if item not in weapons:
                    qty=re.match(r'\s+(\d+)(?:\s|$)',extra)
                    rows.append(('  '+('Ammo' if 'ammo' in item else 'Item'),item.replace('_',' ')+(' × '+qty[1] if qty else ''),''))
        return rows
