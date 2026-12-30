"""Translate literal multiplayer purchase lists into GoH Conquest bot tables."""
import math
import re


_ROOT = 'script/multiplayer/units/'
_MODULE = re.compile(_ROOT + r'([\w-]+)/([\w-]+)\.\1\.lua', re.ASCII | re.I)
_TOKEN = re.compile(
    r'''\s+|--\[(=*)\[.*?(?:\]\1\]|\Z)|--[^\r\n]*|"[^"\\\r\n]*"|'[^'\\\r\n]*'|'''
    r'[a-zA-Z_]\w*|(?:\d+(?:\.\d*)?|\.\d+)|.', re.S | re.ASCII)
_ROLES = {'AT': 'AntiTank', 'AA': 'AirDefense', 'MG': 'MG', 'Artillery': 'Artillery',
          'Mortar': 'Mortar', 'Support': 'InfantryGun', 'Recon': 'Recon', 'Assault': 'Assault'}


def _purchases(data, module):
    # Accept only the literal, single repeating list. Never source Lua or
    # search arbitrary code for snippets resembling a unit declaration.
    tokens = [m[0] for m in _TOKEN.finditer(data.decode('utf-8-sig', 'replace'))
              if not m[0].isspace() and not m[0].startswith('--')]
    pos = 0

    def take(*allowed):
        nonlocal pos
        value = tokens[pos]
        if allowed and value not in allowed:
            raise ValueError
        pos += 1
        return value

    def string():
        token = take()
        if len(token) < 2 or token[0] not in '"\'':
            raise ValueError
        return token[1:-1]

    def table(item):
        take('{')
        items = []
        while tokens[pos] != '}':
            items.append(item())
            if tokens[pos] != '}':
                take(',', ';')
        take('}')
        return items

    def row():
        fields = {}
        def field():
            key = take('unit', 'type', 'priority')
            if key in fields:
                raise ValueError
            take('=')
            if key == 'type':
                fields[key] = table(string)
            elif key == 'unit':
                fields[key] = string()
            else:
                value = take()
                if not re.fullmatch(r'(?:\d+(?:\.\d*)?|\.\d+)', value, re.ASCII):
                    raise ValueError
                fields[key] = float(value)
        table(field)
        return fields['priority'], fields['type'], fields['unit']

    try:
        take('Purchases')
        take('[')
        if string().lower() != module.lower():
            return []
        for token in (']', '=', '{', '{', 'Repeat', '=', '0'):
            take(token)
        take(',', ';')
        take('Units')
        take('=')
        rows = table(row)
        for _ in range(2):
            if tokens[pos] in (',', ';'):
                take()
            take('}')
        return rows if tokens[pos:] in ([], [';']) else []
    except (IndexError, KeyError, ValueError):
        return []


def _classify(tags):
    # MP lists can put Class last and add multiple weapon roles. Only
    # translate ordinary purchases, never doctrine calls or scripted sorties.
    kinds = set(tags)
    levels = kinds & {'Class1', 'Class2', 'Class3'}
    platforms = kinds & {'Infantry', 'Vehicle', 'Armored', 'Tank', 'Cannon', 'SPG'}
    weights = kinds & {'Light', 'Medium', 'Heavy'}
    recognized = platforms | levels | weights | _ROLES.keys() | {'Squad', 'Team', 'Single', 'Aux', 'Transport'}
    if len(platforms) != 1 or len(levels) > 1 or len(weights) > 1 or not kinds <= recognized:
        return None
    platform = platforms.pop()
    infantry = platform == 'Infantry'
    roles = [_ROLES[t] for t in _ROLES if t in kinds]
    if infantry:
        base = ['Infantry', 'Single' if 'Single' in kinds else 'Squad']
        weight = []
        if not roles and 'Squad' in kinds:
            roles = ['Line']
    else:
        base = ['Vehicle' if platform == 'Armored' else platform]
        weight = list(weights) or ['Light']
    # Mounted troops may occupy the light tank slot. Don't infer weapons.
    def array(values):
        return '{' + ', '.join(f'"{v}"' for v in values) + '}'
    description = f'base = {array(base)}, class = {array(weight)}, roles = {array(roles)}'
    return not infantry, description, 4-int(levels.pop()[-1]) if levels else 1


def _render(side, units, purchases):
    canonical = {}
    for name in units:
        if re.fullmatch(r'[\w.-]+\([\w-]+\)', name, re.ASCII) and name.lower().endswith('('+side.lower()+')'):
            if canonical.setdefault(name.lower(), name) != name:
                canonical[name.lower()] = None

    choices = {}
    for priority, kinds, source in purchases:
        name = canonical.get(source.lower())
        classification = _classify(kinds)
        if not name or not classification or name in choices or not 0 < priority < math.inf:
            continue
        spec = units[name]
        mp, cp = float(spec['mp']), spec['cp']
        if (not (0 < mp < math.inf and 0 <= cp < math.inf) or spec.get('offmap')
                or spec.get('owned_only') or 'sp' in spec):
            continue
        support, tags, grade = classification
        choices[name] = (support, mp, cp, tags, grade, priority)

    # GoH filters with IsUnitAvailable before scoring. Keep the cheapest
    # infantry in the same infinite group as support, even on the first wave.
    if all(choice[0] for choice in choices.values()):
        raise ValueError(f'No registered infantry purchases for {side}')
    lines = [f'Purchases["conquest.{side}"] = {{', '    {Repeat = 0, Units = {']
    for index, name in enumerate(sorted(choices, key=lambda n: (*choices[n][:3], n))):
        support, _, _, tags, grade, priority = choices[name]
        # Lower availability numbers have higher selection weight in GoH.
        availability = '1.0' if index == 0 else '1.5' if support or priority < 1 else '1.2'
        lines.append(f'        {{availability = "{availability}", {tags}, grade = "Grade{grade}", '
                     f'posture = {{"Flexible"}}, effects = {{}}, unit = "{name}"}},')
    return '\n'.join([*lines, '    }}', '}', '']).encode('ascii')


def generate_ai(vfs, factions) -> dict[str, bytes]:
    """Build resource-relative modules for all sides, preserving native AI."""
    modules = {}
    for key in sorted(vfs.files):
        match = _MODULE.fullmatch(key)
        if match:
            modules.setdefault(match[1].lower(), []).append(key)
    result = {}
    for side, faction in sorted(factions.items()):
        if not re.fullmatch(r'[\w-]+', side, re.ASCII):
            raise ValueError(f'Invalid purchase side {side!r}')
        path = f'{_ROOT}{side}/conquest.{side}.lua'
        keys = modules.get(side.lower(), [])
        if any(key.lower() == path.lower() for key in keys):
            continue
        rows = []
        for key in keys:
            rows.extend(_purchases(vfs.read(key), key.split('/')[-1][:-4]))
        if not keys:
            # A roster-only conversion has no authored bot restrictions.
            # Fall back solely to registered foot troops with actual crew.
            rows = [(1, ['Infantry', 'Squad'], name) for name, spec in faction['units'].items()
                    if spec.get('crew') and not spec.get('vehicles') and not spec.get('vehicle')]
        result[path] = _render(side, faction['units'], rows)
    return result
