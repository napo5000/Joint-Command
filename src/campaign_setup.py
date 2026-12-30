"""Two-player Day 1 campaigns. Keep the empty planning save outside GOH."""
import os
from pathlib import Path
import re
import secrets
import tempfile

from catalog import DC, TIERS, economy
from conquest import Army, Save, check


from operation import generate


def game_version(home):
    log=home/'log/game.log'
    if log.is_file():
        with log.open('rb') as stream:
            match=re.search(rb'GATES OF HELL - v(\d+\.\d+\.\d+)',stream.read(1024*1024),re.I)
        if match:
            return '"'+match[1].decode('ascii')+'"'
    raise ValueError('Launch GOH once to the main menu so Joint Command can read the game version.')


def create(home,out,files,profile,name,army,enemy,tier,difficulty,template=None,*,region='ostfront',size='Normal',fog=True):
    check(profile.isdigit() and (home/'profiles'/profile).is_dir(),'Choose a GOH profile.')
    name=name.strip()
    check(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,31}',name) and
          not name.lower().startswith(('joint ','client ')) and not Path(name+'.sav').is_reserved(),
          'Use 1–32 letters, digits, spaces, underscores or hyphens. Avoid reserved names.')
    check(army!=enemy and all(re.fullmatch('[a-z0-9_]+',side) and DC+'unit_research_'+side+'.set' in files.files
                             for side in (army,enemy)),'Choose different installed armies.')
    check(tier in TIERS and difficulty in ('easy','normal','hard','heroic'),'Invalid campaign settings.')
    folder=out/'Campaigns'/profile
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/(name.lower()+'.sav')
    target=home/'profiles'/profile/'campaign'/path.name
    check(not os.path.lexists(path) and not os.path.lexists(target),'Campaign name already in use.')
    start=economy(files.text(DC+'resources_'+tier+'.set'))['start']
    info=dict(version='9',gameVersion=game_version(home),seed=str(secrets.randbelow(2**32-1)+1),
              army=army,enemyArmy=enemy,difficulty=difficulty,resources=str(TIERS.index(tier)),
              fogofwar='fog_realistic' if fog else 'fog_off',manualControlMode='3',
              attacking='',playedGames='0',wonGames='0',
              roundsHistory='',**start)
    if template is None:
        info.update(generate(files,region,size,army,enemy,info['seed']))
        if files.mods:
            info['mods']=files.mods
    blank=Save.__new__(Save)
    blank.files={}
    if template is not None:
        check(template.info['playedGames']=='0' and not template.army.rows and not template.army.parts,
              'Choose a fresh GOH campaign before recruiting.')
        check(template.info['gameVersion']==info['gameVersion'],'Create the template with this GOH version.')
        check(enemy==template.info['enemyArmy'],'Keep the template enemy faction.')
        info=dict(template.info,seed=info['seed'],army=army)
        if army!=template.info['army']:
            check(not template.info.get('unlockedResearch'),'Use a template without purchased research to change factions.')
        blank.files=template.files
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        written=blank.write(Path(tmp),name,info,Army())
        os.link(written,path)
    return Save(path)
