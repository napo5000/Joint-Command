"""Resolve mounted magazines independently of the vehicle's reserve stacks."""
import re

from specifications import Stuff
from unit_pricing import _end


_FILL = re.compile(r'"([^"]+)"\s+(\d+)', re.I)
_WEAPON = re.compile(r'"([^"]+)"\s+(filled|filling\s+.+)', re.I | re.S)


def _children(src, name):
    """Read direct fields, skipping sibling groups and unevaluated presets."""
    pos = 0
    tokens = re.compile(r'"(?:[^"\\]|\\.)*"|\(|\{\s*([\w.-]*)')
    while m := tokens.search(src, pos):
        pos = m.end()
        if m[0] == '(':
            pos = _end(src, pos, '(')
        elif m[1] is not None:
            pos = _end(src, pos, '{')
            if m[1].lower() == name:
                yield src[m.end():pos-1].strip()


def _default(vfs, weapon):
    # Reuse the mounted index across all the vehicles in this catalog.
    stuff = getattr(vfs, '_weapon_stuff', None)
    if stuff is None:
        stuff = vfs._weapon_stuff = Stuff(vfs)
    for src in stuff.hierarchy(weapon):
        # A child without a filling inherits its parent. An uncounted or
        # malformed override instead makes the capacity unknown.
        fields = re.findall(r'\{\s*filling\b([^{}]*)\}', src, re.I)
        if fields:
            return _FILL.fullmatch(fields[-1].strip())


def _ammo(value):
    name = ' '.join(value.lower().split()).removeprefix('ammo ').removesuffix(' ammo')
    return name + ' ammo'


def weapon_targets(vfs, src, weights):
    """Return priced, known loads by save state, including unnamed single guns."""
    groups = list(re.finditer(r'\{\s*weaponry\b', src, re.I))
    if len(groups) != 1:
        return {}
    try:
        start = groups[0].end()
        body = src[start:_end(src, start, '{')-1]
        places = list(_children(body, 'place'))
        result = {}
        seen = set()
        for place in places:
            station = re.match(r'"([^"]+)"', place)
            if not station:
                continue
            key = station[1].lower()
            if key in seen:
                result.pop(key, None)
                continue
            seen.add(key)
            weapons = list(_children(place[station.end():], 'weapon'))
            if len(weapons) != 1 or not (m := _WEAPON.fullmatch(weapons[0])):
                continue
            weapon = Stuff.item_key(m[1])
            fill = (_default(vfs, weapon) if m[2].lower() == 'filled'
                    else _FILL.fullmatch(m[2].split(None, 1)[1]))
            if not fill or not (count := int(fill[2])):
                continue
            ammo = _ammo(fill[1])
            if ammo not in weights:
                # A weapon may name only the calibre while its vehicle
                # specifies a particular belt. Never guess between variants.
                prefix = ammo.removesuffix('ammo')
                choices = {_ammo(item) for item in re.findall(
                    r'\{\s*item\s+"([^"]+)"\s+\d+\s*\}', src, re.I)
                    if _ammo(item).startswith(prefix)}
                if len(choices) != 1:
                    continue
                ammo = choices.pop()
            if weights.get(ammo):
                result[key] = [weapon, ammo, count, weights[ammo]]
        if len(places) == 1 and result:
            result[''] = next(iter(result.values()))
        return result
    except ValueError:
        # An incomplete mod definition cannot establish a safe reload target.
        return {}
