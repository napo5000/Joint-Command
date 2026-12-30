"""Build a GOH Workshop package from the selected campaign's own mission script."""
import hashlib
import re
import tempfile
from pathlib import Path
from zipfile import ZipFile, is_zipfile

from conquest import check, refs

NAME='JointCommand'
SCRIPT=Path('map/multi/dcg_script.inc')
INFO=b'''{mod
    {name "JointCommand"}
    {desc "Joint Command - two-player Conquest squad assignment"}
    {minGameVersion "1.069"}
    {maxGameVersion "1.069"}
}
'''
MARK=re.compile(r'\s+"(jc_p2_[1-5]|jc_[nh34][0-9a-f]{12}_[1-5]_[0-9]{1,5})"')
PREFIX=('jc_h','jc_n','jc_3','jc_4')


def clear(army):
    parts=[]
    for part in army.parts:
        if part.startswith('{Tags ') and MARK.search(part):
            part=MARK.sub('',part)
            if '"' not in part:
                continue
        parts.append(part)
    army.parts=parts


def registrations(roster,native='',player=1):
    """Identify each deployed ally member after the two armies' IDs are merged."""
    check(not native or re.fullmatch('[0-9a-f]{12}',native),'Invalid battle tag.')
    check(player in range(4),'Invalid commander.')
    counts=[0]*5
    members={}
    for _,stage,ids,owner in roster:
        if owner!=player or not 1<=stage<=5:
            continue
        for unit in sorted(refs(ids)):
            check(unit not in members,'Duplicate assignment.')
            counts[stage-1]+=1
            prefix=PREFIX[player]
            members[unit]=(f'{prefix}{native}_{stage}_{counts[stage-1]}' if native else f'jc_p2_{stage}')
    return members,tuple(counts)


def all_markers(roster,native):
    players={owner for _,_,_,owner in roster}
    check(players.issubset(range(4 if native else 2)),'Multiple allies require individual battle tags.')
    members={}
    for player in players if native else (1,):
        additions=registrations(roster,native,player)[0]
        check(members.keys().isdisjoint(additions),'Conflicting squad owners.')
        members.update(additions)
    return members


def register(army,roster,native=''):
    clear(army)
    members=all_markers(roster,native)
    # Keep existing tag sets intact. GEM allows several tags per entity.
    for i,part in enumerate(army.parts):
        if part.startswith('{Tags ') and len(refs(part))==1:
            unit=next(iter(refs(part)))
            if unit in members:
                army.parts[i]='{Tags "%s"'%members.pop(unit)+part[5:]
    for unit,marker in sorted(members.items()):
        army.parts.append('{Tags "%s" %s}'%(marker,unit))
    army.validate()


def intact(army,roster,native=''):
    expected=all_markers(roster,native)
    actual=[(unit,marker) for part in army.parts if part.startswith('{Tags ')
            for marker in MARK.findall(part) for unit in refs(part)]
    return bool(expected) and sorted(actual)==sorted(expected.items())


def triggers():
    # Native actor slots in the two-human Conquest layout: AI 1, host 2, ally 3.
    chunks=[]
    for stage in range(1,6):
        tag='jc_p2_'+str(stage)
        selector='{selector {ignore_captured_by_user 0} {tag '+tag+'}}'
        chunks.append('''{"joint_command/stage_%d"
    {condition {terms
        {"1.entities" %s}
        {"2.cmp_i" {var "enemyid$"} {op "=="} {value 1}}
        {"3.cmp_i" {var "dcg_on$"} {op ">"} {value 0}}
    }}
    {actions
        {"delay" {time 0.5}}
        {"player" %s {operation set} {player "3"}}
        {"entity_state" %s {tag_remove %s}}
        {"delay" {time 0.5}}
        {"trigger" {name "joint_command/stage_%d"}}
    }
}'''%(stage,selector,selector,selector,tag,stage))
    return ('\n'+'\n'.join(chunks)+'\n').replace('\n','\r\n').encode('ascii')


_SHARED=('dcg_vars.inc','dcg_functions.inc','dcg_script.inc')
_PILOT=re.compile(rb'(\{Human\s+)"([^"]+/pilot)"(\s+)(0x[\da-f]+)\b',re.I)


def _pilot_placeholders(data,deleted,restored):
    """Keep the mission's linked crew IDs, using its own empty Human convention."""
    if b'{Human ""' not in data:
        return data
    ids=set()
    def replace(match):
        breed='set/breed/'+match[2].decode('latin1').lower()+'.set'
        if breed in restored or not breed.startswith(tuple(deleted)):
            return match[0]
        ids.add(match[4].lower())
        return match[1]+b'""'+match[3]+match[4]
    data=_PILOT.sub(replace,data)
    if not ids:
        return data
    # A mission can also serialize the deleted crew's weapons and clothing.
    # Skip only those inventory bodies, including nested item attributes.
    edits=[]
    for match in re.finditer(rb'\{Inventory\s+(0x[\da-f]+)\b',data,re.I):
        if match[1].lower() not in ids:
            continue
        depth=1
        for token in re.compile(rb'"(?:[^"\\]|\\.)*"|;[^\r\n]*|[{}]').finditer(data,match.end()):
            depth+=(token[0]==b'{')-(token[0]==b'}')
            if not depth:
                edits.append((match.end(),token.start()))
                break
        check(not depth,'Incomplete mission crew inventory.')
    for start,end in reversed(edits):
        data=data[:start]+b' {box {clear}}'+data[end:]
    return data


def mission_overlays(root,mods,*,mission_keys=None):
    """Native compatibility files. Explicit keys replace the default mission filter."""
    overlays={}
    script(root,mods,overlays=overlays,mission_keys=mission_keys,append_orders=False)
    return overlays


def script(root,mods,*,overlays=None,mission_keys=None,append_orders=True):
    from catalog import mod_dirs
    allowed=None if mission_keys is None else set(mission_keys)
    def selected(key):
        return (key.startswith('multi/') and key.endswith('.mi') and
                (key in allowed if allowed is not None else key.endswith('/campaign_capture_the_flag.mi')))
    with ZipFile(root/'resource/map/multi.pak') as archive:
        data=archive.read('multi/dcg_script.inc')
        present={name.lower() for name in archive.namelist() if name.lower().endswith(_SHARED)}
    missions={}
    deleted=set()
    restored=set()
    def inspect(key,read):
        if key.startswith('set/breed/') and key.endswith('/pilot.set'):
            restored.add(key)
        key=key.removeprefix('map/')
        if key.endswith(_SHARED):
            present.add(key)
        elif overlays is not None and selected(key):
            # Nested maps sometimes keep the original "../dcg_*.inc" paths
            # from a flat map. Only forward actual missing shared includes.
            data=read()
            source=re.sub(rb';[^\r\n]*',b'',data.lower())
            refs=re.findall(rb'\(\s*include\s+"\.\.[/\\](dcg_(?:vars|functions|script)\.inc)"\s*\)',source)
            missions[key]=(set(refs),data if _PILOT.search(data) else None)
    for folder in mod_dirs(root,mods):
        if (folder/'map/multi/joint_command.inc').exists():
            continue
        info=folder.parent/'mod.info'
        if overlays is not None and info.is_file():
            rules=re.sub(r';[^\r\n]*','',info.read_text(encoding='utf-8-sig',errors='replace')).lower().replace('\\','/')
            for prefix in re.findall(r'\{\s*delete\s+"resource/(set/breed/[^"]*)"',rules):
                deleted.add(prefix)
                restored={name for name in restored if not name.startswith(prefix)}
            for mask in re.findall(r'\{\s*delete\s+"resource/map/([^"]*)"\s*\}',rules):
                if not mask or mask.endswith('/'):
                    missions={k:v for k,v in missions.items() if not k.startswith(mask)}
                    present={k for k in present if not k.startswith(mask)}
                else:
                    missions.pop(mask,None)
                    present.discard(mask)
        for pak in sorted(folder.rglob('*.pak')):
            if not is_zipfile(pak):
                continue
            with ZipFile(pak) as archive:
                mount=pak.parent.relative_to(folder).as_posix().lower()
                for entry in archive.namelist():
                    key=entry.lower().replace('\\','/').lstrip('/')
                    if mount.startswith('map/') and key.startswith('multi/'):
                        key='map/'+key
                    elif mount!='.' and not key.startswith((mount+'/','map/')):
                        key=mount+'/'+key
                    if overlays is not None and key.endswith((*_SHARED,'/pilot.set','.mi')):
                        inspect(key,lambda:archive.read(entry))
                    if key in ('map/multi/dcg_script.inc','multi/dcg_script.inc','dcg_script.inc'):
                        data=archive.read(entry)
        if (folder/SCRIPT).is_file():
            data=(folder/SCRIPT).read_bytes()
        if overlays is None:
            continue
        for path in (folder/'set/breed').rglob('pilot.set'):
            restored.add(path.relative_to(folder).as_posix().lower())
        for path in (folder/'map/multi').rglob('*'):
            if (path.name.lower() in _SHARED or path.suffix.lower()=='.mi') and path.is_file():
                inspect(path.relative_to(folder).as_posix().lower(),path.read_bytes)
    for key,(includes,mission) in missions.items():
        parent=key.split('/')[1:-2]
        fixed=_pilot_placeholders(mission,deleted,restored) if mission and deleted else mission
        if not parent and fixed==mission:
            continue
        check(all(re.fullmatch(r'[\w .()-]+',p) and p==p.strip(' .') and p and not Path(p).is_reserved()
                  for p in key.split('/')[1:]),'Invalid nested mission path.')
        if fixed!=mission:
            overlays['map/'+key]=fixed
        for raw in includes:
            name=raw.decode('ascii')
            target='/'.join(['multi',*parent,name])
            if target not in present and 'multi/'+name in present:
                overlays['map/'+target]=b'(include "'+b'../'*len(parent)+raw+b'")\r\n'
    # Native ownership never injects triggers. Leave the mounted AI script to GoH.
    if not append_orders:
        return data
    check(all(k in data for k in (b'enemyid$',b'dcg_on$',b'{"player"',b'{operation set}'))
          and b'joint_command' not in data,'Unsupported Conquest mission script.')
    return data+b'\r\n(include "joint_command.inc")\r\n'


def build(root,mods,destination):
    overlays={}
    data=script(root,mods,overlays=overlays)
    destination.mkdir(parents=True,exist_ok=True)
    target=destination/NAME
    check(not target.exists(),'JointCommand already exists. Move the previous package before rebuilding.')
    with tempfile.TemporaryDirectory(dir=destination) as tmp:
        folder=Path(tmp)/NAME
        path=folder/'resource'/SCRIPT
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        path.with_name('joint_command.inc').write_bytes(triggers())
        for key,content in overlays.items():
            overlay=folder/'resource'/key
            overlay.parent.mkdir(parents=True,exist_ok=True)
            overlay.write_bytes(content)
        (folder/'mod.info').write_bytes(INFO)
        folder.rename(target)
    return target


def installed(root):
    local=root/'mods'/NAME
    found=[local] if local.exists() else []
    found.extend(p.parents[3] for p in (root.parents[1]/'workshop/content/400750').glob(
        '*/resource/map/multi/joint_command.inc'))
    return found


def ensure_installed(root):
    """Install once. Preserve existing local packages and Workshop subscriptions."""
    found=installed(root)
    if not found:
        build(root,None,root/'mods')
        return 'JointCommand installed. Enable it last in GOH on both PCs. Restart GOH if already open.'
    if len(found)>1:
        return 'Duplicate JointCommand mods detected. Keep one copy.'
    folder=found[0]
    if not all((folder/file).is_file() for file in ('mod.info',Path('resource')/SCRIPT,
                                                   'resource/map/multi/joint_command.inc')):
        return 'JointCommand installation incomplete. Existing files left untouched.'
    return ''


def identify(root,mods):
    """Recognize local builds and subscriptions without editing Workshop content."""
    found=installed(root)
    if not found:
        return '', 'Manual assignment · mod missing'
    if len(found)!=1:
        return '', 'Remove duplicate JointCommand mods'
    folder=found[0]
    path=folder/'resource'/SCRIPT
    raw=path.read_bytes()
    overlays={}
    if raw!=script(root,mods,overlays=overlays) or path.with_name('joint_command.inc').read_bytes()!=triggers():
        return '', 'Manual assignment · mission script mismatch'
    digest=hashlib.sha256(raw+triggers())
    for key,content in sorted(overlays.items()):
        overlay=folder/'resource'/key
        if not overlay.is_file() or overlay.read_bytes()!=content:
            return '', 'Rebuild JointCommand for these campaign maps'
        digest.update(key.encode()+content)
    key=NAME if folder==root/'mods'/NAME else 'mod_'+folder.name
    return key+'|'+digest.hexdigest(), 'Mod detected · enable last on both PCs'


if __name__=='__main__':
    import argparse
    from manager import game_root
    from conquest import Save
    parser=argparse.ArgumentParser()
    parser.add_argument('destination',type=Path)
    parser.add_argument('--campaign',type=Path)
    args=parser.parse_args()
    print(build(game_root(),Save(args.campaign).info.get('mods') if args.campaign else None,args.destination))
