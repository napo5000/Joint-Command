"""Conquest infantry equipment from mounted breed and item definitions."""
from collections import Counter
from decimal import Decimal
from functools import cache
import re
from zipfile import ZipFile

from conquest import blocks
from unit_pricing import _end
from weapon_fill import _ammo, _children, _default


def _text(data):
    return re.sub(r'("(?:[^"\\]|\\.)*")|;[^\r\n]*', lambda m: m[1] or '',
                  data.removeprefix(b'\xef\xbb\xbf').decode('latin1'))


def breed_sources(vfs):
    if not hasattr(vfs, '_human_breeds'):
        vfs._human_breeds = {key[len('set/breed/'):-4]: _text(vfs.read(key))
                             for key in sorted(vfs.files)
                             if key.startswith('set/breed/mp/') and key.endswith('.set')}
    return vfs._human_breeds


def human_properties(vfs):
    key = 'properties/human.ext'
    if key in vfs.files:
        return _text(vfs.read(key))
    if getattr(vfs, 'layers', None):
        path = vfs.layers[0] / 'properties.pak'
        if path.is_file():
            with ZipFile(path) as archive:
                if key in archive.NameToInfo:
                    return _text(archive.read(key))
    return ''


def _one(src, name):
    groups = list(_children(src, name))
    return groups[0] if len(groups) == 1 else ''


def _body(src, pattern):
    matches = list(re.finditer(pattern, src, re.I))
    if len(matches) != 1:
        return ''
    start = matches[0].end()
    return src[start:_end(src, start, '{')-1]


def _supply_items(vfs, stats):
    supplies = set()
    for path in vfs.files:
        if not path.startswith('set/stuff/'):
            continue
        key = path.rsplit('/', 1)[-1].replace('.', ' ')
        if key not in stats or not re.fullmatch(r'[\w-]+(?: [\w-]+)*', key):
            continue
        category = path.split('/')[2]
        if category in ('med', 'explosive', 'grenade') or key.endswith((' grenade', ' mine')):
            supplies.add(key)
        elif category in ('special', 'melee'):
            # Include engineering tools, not helmets, firearms or melee weapons.
            src = _text(vfs.read(path))
            if (re.match(r'\s*\{\s*item\b', src, re.I) or
                    re.search(r'\{tag\b[^{}]*\b(?:foxhole|trench|engineering\w*)\b', src, re.I)):
                supplies.add(key)
    return supplies


def human_catalog(vfs, data, weights, stats, ammo=None):
    """Share identical kits across breeds, preserving per-mod stack limits."""
    ammo = ammo or {}
    supplies = _supply_items(vfs, stats)
    prices = {}
    kits = []
    indices = {}
    breeds = {}
    try:
        inventory = _body(human_properties(vfs), r'\{\s*extender\s+"inventory"')
        size = _one(_one(inventory, 'box'), 'size')
        size = list(map(int, size.split())) if re.fullmatch(r'[1-9]\d?\s+[1-9]\d?', size) else None
        human = _one(_body(data, r'\{\s*resupplycost\b'), 'human')
        new = re.fullmatch(r'(\d+(?:\.\d*)?|\.\d+)\s+AP', _one(human, 'newitem'), re.I)
    except ValueError:
        size = new = None

    @cache
    def default(weapon):
        return _default(vfs, weapon)

    for breed, src in breed_sources(vfs).items():
        try:
            inventory = _one(_one(src, 'breed'), 'inventory')
            entries = list(_children(inventory, 'item'))
        except ValueError:
            continue
        targets = Counter()
        weapons = {}
        for entry in entries:
            item = re.fullmatch(r'"([^"]+)"(?:\s+(.+))?', entry, re.S)
            if not item:
                continue
            name = ' '.join(item[1].lower().split())
            args = item[2] or ''
            if args.lower() == 'filled' or args.lower().startswith('filling '):
                fill = (default(name) if args.lower() == 'filled' else
                        re.fullmatch(r'filling\s+"([^"]+)"\s+(\d+)', args, re.I))
                if fill and (key := _ammo(fill[1])) in weights and int(fill[2]) > 0:
                    if weapons.setdefault(name, (key, int(fill[2]))) != (key, int(fill[2])):
                        weapons[name] = None
                    prices[key] = [ammo.get(key, [1])[0], weights[key]]
                continue
            # GoH stores a nominal count and optional random variation.
            # Use whole units at the nominal value without rerolling each visit.
            amount = re.fullmatch(r'(\d+)(?:\.\d+)?(?:\s+\d+(?:\.\d+)?)?', args or '1')
            if not amount or not int(amount[1]):
                continue
            if name.startswith('ammo '):
                name = _ammo(name)
            if name in weights:
                prices[name] = [ammo.get(name, [1])[0], weights[name]]
            elif name in supplies and new and Decimal(new[1]) > 0:
                prices[name] = [stats[name].get('block', 1), None]
            else:
                continue
            targets[name] += int(amount[1])
        weapons = {k: v for k, v in weapons.items() if v}
        if targets or weapons:
            key = tuple(targets.items()), tuple(weapons.items())
            if key not in indices:
                indices[key] = len(kits)
                kits.append([dict(targets), {k: list(v) for k, v in weapons.items()}])
            breeds[breed] = indices[key]
    return dict(breeds=breeds, kits=kits, items=prices, size=size, new_item=new[1] if new else None)


_TOKENS = r'"[^"]+"(?:\s+"[^"]+")*'
_ITEM = re.compile(
    r'\{item\s+(?P<name>'+_TOKENS+r')'
    r'(?:\s+(?P<loaded>filled|filling\s+(?P<ammo>'+_TOKENS+r')))?'
    r'(?:\s+(?P<count>\d+))?\s+\{cell (?P<x>\d+) (?P<y>\d+)\}'
    r'(?:\s*\{user "[^"]+"\})?\}')


def _name(tokens):
    return ' '.join(re.findall(r'"([^"]+)"', tokens)).lower()


def _placement(items, size, sizes):
    """Reserve saved item footprints, including held weapons and looted gear."""
    if not size:
        return
    width, height = size
    occupied = set()

    def cells(x, y, w, h):
        return {(a, b) for a in range(x, x + w) for b in range(y, y + h)}

    for name, m in items:
        if name not in sizes:
            return  # Without a loot footprint, only refill existing stacks.
        x, y = int(m['x']), int(m['y'])
        w, h = sizes[name]
        area = cells(x, y, w, h)
        if x+w > width or y+h > height or occupied & area:
            return
        occupied.update(area)

    def place(name):
        if name not in sizes:
            return
        w, h = sizes[name]
        for y in range(height-h+1):
            for x in range(width-w+1):
                area = cells(x, y, w, h)
                if occupied.isdisjoint(area):
                    occupied.update(area)
                    return x, y
    return place


def refill_human(part, breed, rules, budget=None):
    """Return a rewritten explicit infantry inventory and AP spent, or None for a legacy breed."""
    supplies = rules.get('human_supplies', {})
    idx = supplies.get('breeds', {}).get(breed.lower())
    if idx is None:
        return None
    targets, weapons = supplies['kits'][idx]
    unchanged = part, Decimal(0)
    inv = re.match(r'\{Inventory 0x[\da-fA-F]+\b', part)
    if not inv:
        return unchanged
    children = list(blocks(part, inv[0][1:]))
    if len(children) != 1 or not children[0].startswith('{box'):
        return unchanged
    box = children[0]
    records = list(blocks(box, 'box'))
    if not records:
        return unchanged
    if records[0] != '{clear}':
        # A delta box inherits the rest of the breed's inventory. Only its
        # explicitly saved ammunition stacks can safely be topped up.
        return None
    items = []
    missing = Counter(targets)
    for record in records[1:]:
        m = _ITEM.fullmatch(record)
        if not m:
            return unchanged  # Could be a second item or an unrecognized attachment.
        name = _name(m['name'])
        items.append((name, m))
        missing[name] -= 1 if m['loaded'] else int(m['count'] or 1)

    spent = Decimal(0)
    def purchase(name, count, *, quote=False):
        nonlocal spent
        weight = supplies['items'][name][1]
        if weight is None:
            price = Decimal(supplies['new_item'])
        elif rules.get('ammo_rate'):
            price = Decimal(weight) * Decimal(rules['ammo_rate']) / 1000
        else:
            return 0
        if price <= 0:
            return 0
        if budget is not None:
            count = min(count, int((budget - spent) // price))
        if not quote:
            spent += count * price
        return count

    # Count all stacks first, including loot. A nearly empty stack alongside
    # a full spare does not justify purchasing beyond the soldier's loadout.
    out = []
    pos = 0
    for name, m in items:
        current = int(m['count'] or 1)
        added = 0
        if m['ammo'] and name in weapons:
            ammo, capacity = weapons[name]
            if _name(m['ammo']) == ammo and current < capacity:
                added = purchase(ammo, capacity-current)
        elif not m['loaded'] and missing[name] > 0:
            capacity = supplies['items'][name][0]
            if current < capacity:
                added = purchase(name, min(capacity-current, missing[name]))
                missing[name] -= added
        if added:
            start = box.index(m[0], pos)
            out.append(box[pos:start])
            if m['count']:
                out.append(m[0][:m.start('count')] + str(current+added) + m[0][m.end('count'):])
            else:
                offset = m.end('ammo' if m['ammo'] else 'name')
                out.append(m[0][:offset] + ' ' + str(current+added) + m[0][offset:])
            pos = start + len(m[0])
    out.append(box[pos:-1])
    if any(n > 0 for n in missing.values()):
        place = _placement(items, supplies['size'], rules.get('ammo_sizes', {}))
        if place:
            for name in targets:
                if not re.fullmatch(r'[\w.-]+(?: [\w.-]+)*', name):
                    continue
                while missing[name] > 0 and purchase(name, 1, quote=True):
                    cell = place(name)
                    if cell is None:
                        break
                    count = purchase(name, min(missing[name], supplies['items'][name][0]))
                    if not count:
                        break
                    tokens = ' '.join('"'+word+'"' for word in name.split())
                    quantity = ' '+str(count) if count > 1 else ''
                    out.append('{item %s%s {cell %d %d}}' % (tokens, quantity, *cell))
                    missing[name] -= count
    if not spent:
        return unchanged
    return part.replace(box, ''.join(out)+'}', 1), spent
