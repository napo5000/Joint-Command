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
    {desc "Joint Command Online - two-player Conquest squad assignment"}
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


def script(root,mods):
    from catalog import mod_dirs
    with ZipFile(root/'resource/map/multi.pak') as archive:
        data=archive.read('multi/dcg_script.inc')
    for folder in mod_dirs(root,mods):
        if (folder/'map/multi/joint_command.inc').exists():
            continue
        for pak in sorted(folder.rglob('*.pak')):
            if not is_zipfile(pak):
                continue
            with ZipFile(pak) as archive:
                for entry in archive.namelist():
                    key=entry.lower().replace('\\','/')
                    if key in ('map/multi/dcg_script.inc','multi/dcg_script.inc','dcg_script.inc'):
                        data=archive.read(entry)
        if (folder/SCRIPT).is_file():
            data=(folder/SCRIPT).read_bytes()
    check(all(k in data for k in (b'enemyid$',b'dcg_on$',b'{"player"',b'{operation set}'))
          and b'joint_command' not in data,'Unsupported Conquest mission script.')
    return data+b'\r\n(include "joint_command.inc")\r\n'


def build(root,mods,destination):
    data=script(root,mods)
    destination.mkdir(parents=True,exist_ok=True)
    target=destination/NAME
    check(not target.exists(),'JointCommand already exists. Move the previous package before rebuilding.')
    with tempfile.TemporaryDirectory(dir=destination) as tmp:
        folder=Path(tmp)/NAME
        path=folder/'resource'/SCRIPT
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        path.with_name('joint_command.inc').write_bytes(triggers())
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
    if raw!=script(root,mods) or path.with_name('joint_command.inc').read_bytes()!=triggers():
        return '', 'Manual assignment · mission script mismatch'
    key=NAME if folder==root/'mods'/NAME else 'mod_'+folder.name
    return key+'|'+hashlib.sha256(raw+triggers()).hexdigest(), 'Mod detected · enable last on both PCs'


if __name__=='__main__':
    import argparse
    from manager import game_root
    from conquest import Save
    parser=argparse.ArgumentParser()
    parser.add_argument('destination',type=Path)
    parser.add_argument('--campaign',type=Path)
    args=parser.parse_args()
    print(build(game_root(),Save(args.campaign).info.get('mods') if args.campaign else None,args.destination))
