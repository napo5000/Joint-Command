"""End temporary evacuation effects between Conquest battles."""
import json
from pathlib import Path
import re
from zipfile import BadZipFile

from conquest import HEX, MID, QUOTED, Save, blocks, refs, wrap
from joint_orders import MARK


_HUMAN = re.compile(r'\{(Human\s+(' + QUOTED.pattern + r')\s+(' + HEX.pattern + r'))')
_TIMER = re.compile(r'\{Knockdown\s+(\d+(?:\.\d+)?)\}')
_VOLUME = re.compile(r'\{Volume\s+"[^"]+"\s+\{able\s*((?:\{(?:bullet|contact|blast) 0\}\s*){3})\}\s*\}')
_TAG = '"mir_evacuated"'
_DEAD = '{FsmState "dead"}'


def _evacuated(fields, tagged):
    # The game can drop the tag before writing the survivor. Require the
    # accompanying input locks and a mission-long timer in that case.
    timer = next((m for f in fields if (m := _TIMER.fullmatch(f))), None)
    if not timer or float(timer[1]) <= 0:
        return False
    if tagged:
        return True
    return (float(timer[1]) >= 3600 and '{DisableObstacles}' in fields
            and any(f.startswith('{Able ') and {'"-select"', '"-minimap"'} <= set(QUOTED.findall(f))
                    for f in fields))


def _standing(fields):
    for field in fields:
        if _TIMER.fullmatch(field) or field in ('{DisableObstacles}', _DEAD):
            continue
        # Leave ordinary volumes (especially "ram") and other abilities alone.
        volume = _VOLUME.fullmatch(field)
        if volume and len(set(re.findall(r'\{(\w+) ', volume[1]))) == 3:
            continue
        if field.startswith('{Able '):
            field = re.sub(r'\s+"-(?:select|minimap)"', '', field)
            if field == '{Able}':
                continue
        if field.startswith('{xform zl '):
            field = '{xform zl ' + field[1:-1].split()[2] + '}'
        yield field
    if not any(f.startswith('{FsmState ') and f != _DEAD for f in fields):
        yield '{FsmState "stand_noaim"}'


def _markers(army):
    return {unit: marker for p in army.parts if p.startswith('{Tags ')
            for marker in MARK.findall(p) if not marker.startswith('jc_p2_') for unit in refs(p)}


def recover(army, *, prior=()):
    """Modify a deployment/result copy only. Never fill a missing squad slot."""
    if not prior and not any('{Knockdown ' in p for p in army.parts):
        return set()
    tagged = {unit for p in army.parts if p.startswith('{Tags ') and _TAG in p for unit in refs(p)}
    markers = _markers(army)
    recovered = set()
    identities = set()
    for i, part in enumerate(army.parts):
        if '{Knockdown ' not in part and not (prior and _DEAD in part):
            continue
        match = _HUMAN.match(part)
        if not match:
            continue
        root, breed, unit = match.groups()
        fields = list(blocks(part, root))
        mid = MID.search(part)
        marker = markers.get(unit)
        # Old builds let GoH consume the timer and write a dead animation
        # even at full HP. Only repair it with evidence from that deployment.
        if _DEAD in fields:
            if (breed, marker or (mid and mid[1])) not in prior:
                continue
        elif not _evacuated(fields, unit in tagged):
            continue
        hp = re.search(r'\{Health\s+(?:\{current\s+)?([-\d.eE+]+)\}', part)
        if hp and not float(hp[1]) > 0:
            continue
        army.parts[i] = wrap(root, _standing(fields), 2)
        recovered.add(unit)
        if marker:
            identities.add((breed, marker))
        if mid:
            identities.add((breed, mid[1]))
    if recovered & tagged:
        parts = []
        for part in army.parts:
            if part.startswith('{Tags ') and _TAG in part and refs(part) <= recovered:
                part = re.sub(r'\s+"mir_evacuated"', '', part)
                if '"' not in part:
                    continue
            parts.append(part)
        army.parts = parts
    return identities


def _returned_mids(session, prior, meta):
    # A pre-fix host already split the result and stripped its native marks.
    # Use the archived result to map the deployment marks to the new MIDs.
    for path in (session/'backups').glob('*.sav'):
        if path.stem == meta.get('original'):
            continue
        saved = Save(path)
        if saved.digest != path.stem or saved.info['playedGames'] != str(int(meta['shared']['playedGames']) + 1):
            continue
        markers = _markers(saved.army)
        for part in saved.army.parts:
            if _DEAD not in part or not (match := _HUMAN.match(part)):
                continue
            _, breed, unit = match.groups()
            if (breed, markers.get(unit)) in prior and (mid := MID.search(part)):
                yield breed, mid[1]


def recover_legacy(army, folder, info, *, preparing=False):
    """Find the exact prior mission for survivors re-saved by older builds."""
    if not any(p.startswith('{Human ') and _DEAD in p for p in army.parts):
        return
    folder = Path(folder)
    if preparing:
        sessions = (p.parent for p in folder.glob('Joint */returned.txt'))
    else:
        sessions = (folder,)
    for session in sessions:
        try:
            meta = json.loads((session/'commanders.json').read_bytes())
            shared = meta['shared']
            if (meta['name'].casefold() != info.get('name', '').strip('"').casefold()
                    or int(shared['playedGames']) + 1 != int(info['playedGames'])
                    or info['seed'] not in (shared['seed'], meta.get('lobby_seed'))):
                continue
            export = Save(session/(session.name.lower() + '.sav'))
            if export.info['seed'] != shared['seed'] or export.info['playedGames'] != shared['playedGames']:
                continue
            prior = recover(export.army)
            if preparing and prior and meta.get('native'):
                prior = set(_returned_mids(session, prior, meta))
        except (OSError, ValueError, KeyError, BadZipFile, TypeError, AttributeError):
            continue
        if prior:
            recover(army, prior=prior)
            return
