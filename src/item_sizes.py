"""Inventory footprints for non-ammunition items in Conquest vehicle boxes."""
from functools import cache
import re

from unit_pricing import _end
from weapon_fill import _children


def inventory_stats(vfs):
    """Inherit footprint, stack limit and weight independently from mounted stuff."""
    paths = {}
    for path, entry in vfs.files.items():
        if not path.startswith('set/stuff/'):
            continue
        name = path.rsplit('/', 1)[-1]
        if not name or name.startswith('.') or name.endswith(('.ammo', '.fsm')):
            continue
        # GoH stores e.g. nbks.grenade as "nbks" "grenade" in the save.
        key = name.removesuffix('.weapon').replace('.', ' ')
        layer = entry[0]
        if key not in paths or layer > paths[key][0]:
            paths[key] = layer, path
        elif layer == paths[key][0]:
            paths[key] = layer, None  # Ambiguous ID within this layer.

    @cache
    def definition(key):
        path = paths.get(key, (None, None))[1]
        if not path:
            return None, None
        data = vfs.read(path).removeprefix(b'\xef\xbb\xbf').decode('latin1')
        data = re.sub(r'("(?:[^"\\]|\\.)*")|;[^\r\n]*', lambda m: m[1] or '', data).strip()
        root = re.match(r'\{\s*([\w-]+)\b', data)
        if not root or _end(data, 1, '{') != len(data):
            return None, None
        fields = list(_children(data[root.end():-1], 'inventory'))
        values = {}
        if fields:
            for field, pattern, convert in (
                    ('size', r'[1-9]\d?\s+[1-9]\d?', lambda s:list(map(int,s.split()))),
                    ('block', r'[1-9]\d{0,6}', int),
                    ('weight', r'(?:\d+(?:\.\d*)?|\.\d+)', str)):
                items = [item for group in fields for item in _children(group, field)]
                if items:
                    # An unrecognized override masks only its own field.
                    values[field] = (convert(items[0]) if len(items)==1 and
                                     re.fullmatch(pattern,items[0]) else None)
        if root[1].lower() == 'from' and (parent := re.match(r'\s*"([^"]+)"', data[root.end():])):
            name = ' '.join(parent[1].lower().split())
            if name.startswith('pattern '):
                name = name[8:] + ' pattern'
            return values, name
        return values, None

    result = {}
    for key in paths:
        if key.endswith(' pattern'):
            continue
        name = key
        visited = set()
        merged = {}
        while name and name not in visited and len(visited) < 16:
            visited.add(name)
            try:
                values, name = definition(name)
            except ValueError:
                break  # A malformed mod entry does not invalidate other items.
            for field,value in (values or {}).items():
                merged.setdefault(field,value)
        if stats:={k:v for k,v in merged.items() if v is not None}:
            result[key] = stats
    return result


def inventory_sizes(vfs):
    return {k:v['size'] for k,v in inventory_stats(vfs).items() if 'size' in v}
