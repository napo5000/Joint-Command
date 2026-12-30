"""Two-player Day 1 campaigns. Keep the empty planning save outside GOH."""
import os
from pathlib import Path
import re
import secrets
import tempfile

from catalog import DC, TIERS, economy, require_conquest
from conquest import Army, Save, check


from operation import generate,installed_side


def game_version(home):
    log=home/'log/game.log'
    if log.is_file():
        with log.open('rb') as stream:
            match=re.search(rb'GATES OF HELL - v(\d+\.\d+\.\d+)',stream.read(1024*1024),re.I)
        if match:
            return '"'+match[1].decode('ascii')+'"'
    raise ValueError('Launch GOH once to the main menu so Joint Command can read the game version.')


def create(home,out,files,profile,name,army,enemy,tier,difficulty,template=None,*,region='ostfront',size='Normal',fog=True,mission=None):
    require_conquest(files)
    check(profile.isdigit() and (home/'profiles'/profile).is_dir(),'Choose a GOH profile.')
    name=name.strip()
    check(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,31}',name) and
          not name.lower().startswith(('joint ','client ')) and not Path(name+'.sav').is_reserved(),
          'Use 1–32 letters, digits, spaces, underscores or hyphens. Avoid reserved names.')
    check(army!=enemy and installed_side(files,army) and installed_side(files,enemy,enemy=True),
          'Choose different installed armies.')
    check(tier in TIERS and difficulty in ('easy','normal','hard','heroic'),'Invalid campaign settings.')
    folder=out/'Campaigns'/profile
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/(name.lower()+'.sav')
    target=home/'profiles'/profile/'campaign'/path.name
    check(not os.path.lexists(path) and not os.path.lexists(target),'Campaign name already in use.')
    info=dict(version='9',gameVersion=game_version(home),seed=str(secrets.randbelow(2**32-1)+1),
              army=army,enemyArmy=enemy,difficulty=difficulty,resources=str(TIERS.index(tier)),
              fogofwar='fog_realistic' if fog else 'fog_off',manualControlMode='3',
              attacking='',playedGames='0',wonGames='0',
              roundsHistory='')
    if template is None:
        rules=DC+'resources_'+tier+'.set'
        check(rules in files.files,'Missing campaign economy for '+tier)
        info.update(economy(files.text(rules))['start'])
        info.update(generate(files,region,size,army,enemy,info['seed'],tier=tier,mission=mission))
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
