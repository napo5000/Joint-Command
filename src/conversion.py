"""Recognize multiplayer-only rosters and retire legacy conversion overlays.
"""
import hashlib
from io import BytesIO
import json
import os
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from unit_pricing import UnitTable, _number
from mod_stack import identity

MP='set/multiplayer/units/'
DC='set/dynamic_campaign/'
NAME='JointCommandConquest'
INFO=b'''{mod
    {name "JointCommandConquest"}
    {desc "Joint Command - locally generated Conquest roster"}
    {minGameVersion "1.069"}
    {maxGameVersion "1.069"}
}
'''


def _matchups(files, players):
    from operation import sections,region_maps
    pools=region_maps(files.text(DC+'map_points.set'),files.text(DC+'values.set'))
    regions=[name for name,pool in pools.items() if pool and re.fullmatch('[a-z0-9_-]+',name)]
    values=dict(sections(files.text(DC+'values.set'))).get('regions','')
    configured={}
    for region,body in sections(values):
        allowed=dict(sections(body)).get('availablematchups','')
        pairs=[(a,b) for a,b in re.findall(r'"\s*([\w-]+)\s+([\w-]+)\s*"',allowed.lower())
               if a in players and b in players and a!=b]
        if pairs:
            configured[region]=list(dict.fromkeys(pairs))
    # Respect directional and regional restrictions whenever the conversion
    # specifies its own sides. Legacy vanilla matchups may be entirely stale.
    if configured:
        return {r:configured[r] for r in regions if r in configured},False
    sides=sorted(players)
    pairs=[(a,b) for a in sides for b in sides if a!=b]
    return {r:pairs for r in regions},True


def multiplayer_armies(files):
    """Find a replacement multiplayer roster with no matching Conquest layer."""

    def replaced(key):
        return key in files.files and files.files[key][0]>0
    if MP+'common.set' not in files.files:
        return
    if not replaced(MP+'common.set') and not any(
            replaced(k) for k in files.files if re.fullmatch(MP+r'roster_[\w-]+\.set',k)):
        return
    armies={m[1] for k in files.files if (m:=re.fullmatch(r'set/multiplayer/armies/([a-z0-9_-]+)\.set',k))
            and replaced(k)}
    # A balance patch for a different army is not a Conquest implementation
    # for the multiplayer roster. Only consider definitions for these sides.
    if replaced(MP+'roster_conquest.set') or any(
            replaced(DC+'unit_research_'+side+'.set') or
            replaced(MP+'conquest/units_'+side+'.set') for side in armies):
        return
    armies={side for side in armies if DC+'unit_research_'+side+'.set' not in files.files}
    if len(armies)<2:
        return
    table=UnitTable(files.text(MP+'common.set'))
    players={u.args['side'] for u in table.units if u.content} & armies
    if len(players)<2:
        return
    return players,table


def discover(files):
    # Historical roster inspection only. Never synthesize a live campaign.
    result=multiplayer_armies(files)
    if not result:
        return
    players,table=result
    matchups,synthesize=_matchups(files,players)
    files.conversion_matchups=matchups
    files.conversion_synthesize_matchups=synthesize
    files.conversion_players=players
    files.conversion_enemies={b for pairs in matchups.values() for _,b in pairs}
    files.conversion_table=table
    # No MP purchase has a native research prerequisite. Preserve the
    # mounted campaign's stage/defence progression, removing references
    # to squads that the conversion replaced.
    from catalog import research_grid
    files.conversion_upgrades={}
    for key in sorted(files.files):
        source=re.fullmatch(DC+r'unit_research_([\w-]+)\.set',key)
        if source:
            _,tech=research_grid(files,source[1])
            upgrades={k:v for k,v in tech.items() if v.get('upgrade')
                      and k.startswith(('reinforcement_stage_', 'defense_level_'))}
            if upgrades:
                files.conversion_upgrades={k:dict(v,requires=[p for p in v['requires'] if p in upgrades])
                                           for k,v in upgrades.items()}
                break


def grid(files,side):
    nodes=files.conversion_upgrades.copy()
    names=dict.fromkeys(u.name for u in files.conversion_table.units if u.args['side']==side and u.content)
    first_row=1+int(max((t['pos'][1] for t in nodes.values()),default=0))
    for i,name in enumerate(names):
        nodes[name]=dict(requires=[],rp='0',pos=[i%8,first_row+i//8])
    return nodes


def _roster(files):
    """Emit the same members GoH priced, without the MP-only restrictions."""
    table=files.conversion_table
    rows=['{units']
    def attributes(name,side=None):
        fields=table.metadata.get(name.lower(),{})
        tags=fields.get('tags','').split()
        if side:
            tags=['conquest','conquestonly',side]+[t for t in tags if t!='all']
        if any(not re.fullmatch(r'[\w.-]+',tag,re.ASCII) for tag in tags):
            raise ValueError('Unsupported conversion tags for '+name)
        attrs=['{tags "'+' '.join(dict.fromkeys(tags))+'"}'] if tags else []
        if 'info' in fields:
            if not re.fullmatch(r'[\w.-]+',fields['info'],re.ASCII):
                raise ValueError('Unsupported conversion info for '+name)
            attrs.append('{info '+fields['info']+'}')
        for k in ('cw','score'):
            if k in fields:
                attrs.append('{'+k+' '+format(_number(fields[k]),'f')+'}')
        if 'score' not in fields:
            attrs.append('{score_factor 0.05}')
        return ' '.join(attrs)
    used={name for faction in files.conversion_factions.values() for name in faction['units']}
    squads={u.name:u for u in table.units if u.name in used}
    members={token.partition(':')[0].lower() for u in squads.values()
             for token in re.sub('[()]',' ',u.content).split() if not token.endswith(':0')}
    for name in sorted(members):
        if name=='*' or name in squads:
            continue
        if not re.fullmatch(r'[\w./-]+',name,re.ASCII) or '..' in name or name.startswith('/'):
            raise ValueError('Unsupported conversion member '+name)
        human=name.startswith('mp/')
        registry=table.soldiers if human else table.chassis
        if name not in registry and not human:
            # An unregistered transport is referenced by its entity ID.
            continue
        cost,cp=registry.get(name,(0,0))
        fields='{basic} {breed}' if human else ''
        rows.append(f'{{"{name}" {fields} {attributes(name)} {{cp {cp}}} {{cost {cost}}}}}')
    for name,u in sorted(squads.items()):
        side=u.args['side']
        if not (re.fullmatch(r'[\w.-]+\([\w-]+\)',name,re.ASCII)
                and re.fullmatch(r'[\w /:().*+-]+',u.content,re.ASCII)
                and re.fullmatch(r'[\w-]+',side,re.ASCII)):
            raise ValueError('Unsupported conversion unit '+name)
        button=u.button if re.fullmatch(r'[\w-]+',u.button,re.ASCII) else 'inf1'
        rows.append(f'{{"{name}" {{content "{u.content}"}} {attributes(name,side)} '
                    f'{{button "{button}"}} {{charge {{delay 0}}{{interval 0}}}} '
                    f'{{cp {u.cp}}} {{cost {u.price.base}}} {{squad_cost_factor {u.price.factor}}} '
                    f'{{round_multiple {u.price.multiple}}} {{level 1}} '
                    '{research_stage 1} {research_stage_max 99}}')
    return ('\n'.join(rows)+'\n}\n').encode('ascii')


def _research(faction):
    rows=['{IconGap 28}']
    for name,node in faction['tech'].items():
        if name not in faction['units'] and not node.get('upgrade'):
            continue
        kind='tech ' if node.get('upgrade') else ''
        prereqs=' '.join(node['requires'])
        x,y=node['pos']
        rows.append(f'{{{kind}"{name}" requires "{prereqs}" costs {node["rp"]} position {x:g} {y:g}}}')
    return ('\n'.join(rows)+'\n').encode('ascii')


def _values(files):
    """Replace stale matchups only, retaining other mounted campaign rules."""
    from conquest import blocks
    def patch(text, changes):
        if isinstance(changes,str):
            return changes
        result=[]
        pending=dict(changes)
        for block in blocks('{root '+text+'}','root'):
            header=re.match(r'\{\s*([^\s{}]+)',block)
            key=header[1].lower()
            if key in changes:
                pending.pop(key,None)
                body=patch(block[header.end():-1],changes[key])
                block=block[:header.end()]+'\n'+body+'\n}'
            result.append(block)
        for key,change in pending.items():
            name={'regions':'Regions','availablematchups':'AvailableMatchups'}.get(key,key)
            result.append('{'+name+'\n'+patch('',change)+'\n}')
        return '\n'.join(result)

    regions={}
    for region,pairs in files.conversion_matchups.items():
        if not re.fullmatch('[a-z0-9_-]+',region):
            raise ValueError('Invalid conversion region')
        pair_list='\n'.join(f'"{a} {b}"' for a,b in pairs)
        regions[region]={'availablematchups':pair_list}
    return patch(files.text(DC+'values.set'),{'regions':regions}).encode('latin1')


def build(files):
    """Build in memory so each peer can verify the same package before installation."""
    from conversion_ai import generate_ai
    from joint_orders import mission_overlays
    factions=files.conversion_factions
    if set(factions)!=files.conversion_players or any(f['skipped'] for f in factions.values()):
        raise ValueError('Incomplete conversion roster. Check the installed mods and load order.')
    from operation import settings,missions
    regions,_,pools=settings(files)
    keys={'/'.join(m.path.split(':')[:2])+'.mi' for region in regions
          for m in missions(files,pools[region])}
    paths=mission_overlays(files.layers[0].parent,files.mods,mission_keys=keys)
    paths.update(generate_ai(files,{s:factions[s] for s in files.conversion_enemies}))
    paths[MP+'roster_conquest.set']=_roster(files)
    for side,faction in factions.items():
        paths[DC+'unit_research_'+side+'.set']=_research(faction)
    if files.conversion_synthesize_matchups:
        paths[DC+'values.set']=_values(files)
    original=files.read(DC+'map_points.set')
    def normalize(match):
        folder,mode=match.groups()
        path=folder.rstrip().replace(b'\\',b'/').lower()+b'/'+mode.lower()+b'.mi'
        return folder.rstrip()+b':'+mode if path.decode('utf-8','replace') in keys else match[0]
    normalized=re.sub(rb'(multi[/\\][^":\r\n]+?)[ \t]*:[ \t]*([a-z0-9_-]+)(?=[:"])',
                      normalize,original,flags=re.I)
    if normalized!=original:
        paths[DC+'map_points.set']=normalized
    stream=BytesIO()
    with ZipFile(stream,'w') as pak:
        pak.comment=_source_id(files.mods)
        for key,blob in sorted(paths.items()):
            if key.startswith('/') or '\\' in key or ':' in key or '..' in key.split('/'):
                raise ValueError('Invalid conversion asset path')
            pak.writestr(ZipInfo(key),blob,compress_type=ZIP_DEFLATED)
    files.conversion_pack=stream.getvalue()
    return hashlib.sha256(files.conversion_pack).hexdigest()


def _source_id(mods):
    names=[k for k in identity(mods) if k!=NAME.casefold()]
    return hashlib.sha256(json.dumps(names).encode()).hexdigest().encode()


def source_stack(root,mods):
    """Keep a retained battle overlay out of permanent campaign settings."""
    names=identity(mods)
    overlay=NAME.casefold()
    if overlay not in names:
        return mods
    if names[0]!=overlay or names.count(overlay)!=1:
        raise ValueError('Enable JointCommandConquest last in GoH or disable it between campaigns.')
    folder=root/'mods'/NAME
    _verified(folder)
    with ZipFile(folder/'resource/conquest.pak') as pak:
        if pak.comment!=_source_id(mods):
            raise ValueError('Disable JointCommandConquest in GoH before changing mods.')
    return mods.split('"',2)[2].strip() or None


def _verified(folder):
    resource=folder/'resource'
    info,archive,stamp=folder/'mod.info',resource/'conquest.pak',folder/'catalog.sha256'
    for path in (folder.parent,folder,resource,info,archive,stamp):
        if path.is_symlink() or path.is_junction():
            raise ValueError('Cannot update linked conversion folders.')
    if (set(folder.iterdir())!={info,resource,stamp} or set(resource.iterdir())!={archive}
            or info.read_bytes()!=INFO or stamp.read_bytes()!=hashlib.sha256(archive.read_bytes()).hexdigest().encode()):
        raise ValueError('Local conversion files changed. Joint Command left them untouched.')
    return stamp.read_bytes().decode('ascii')


def install(root,blob,*,running=False):
    """Replace only a complete, unmodified generated directory. Never touch Workshop files."""
    mods=root/'mods'
    folder=mods/NAME
    if mods.is_junction() or mods.is_symlink() or folder.is_symlink() or folder.is_junction():
        raise ValueError('Cannot install in a linked conversion folder.')
    stamp=hashlib.sha256(blob).hexdigest()
    if folder.exists() and _verified(folder)==stamp:
        return
    if running:
        raise ValueError('Close GoH to finish preparing the conversion, then reconnect.')
    mods.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=mods) as temp:
        from pathlib import Path
        stage=Path(temp)/'new'
        (stage/'resource').mkdir(parents=True)
        (stage/'mod.info').write_bytes(INFO)
        (stage/'resource/conquest.pak').write_bytes(blob)
        (stage/'catalog.sha256').write_text(stamp,encoding='ascii')
        backup=Path(temp)/'old'
        if folder.exists():
            _verified(folder)
            os.rename(folder,backup)
        try:
            os.rename(stage,folder)
        except OSError:
            if backup.exists():
                os.rename(backup,folder)
            raise


def remove(root):
    folder=root/'mods'/NAME
    if folder.exists():
        _verified(folder)
        for key in ('resource/conquest.pak','mod.info','catalog.sha256'):
            (folder/key).unlink()
        (folder/'resource').rmdir()
        folder.rmdir()
