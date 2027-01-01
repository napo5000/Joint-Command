"""Fuel capacity from mounted GEM definitions and edits to saved tank levels."""
from decimal import Decimal
import posixpath
import re

from conquest import blocks, check
from unit_pricing import _end


_NUMBER = r'(?:\d+(?:\.\d*)?|\.\d+)'
_SOURCE = re.compile(r'\(\s*include\s+"([^"]+)"\s*\)|\(\s*"mobility[^"]*"|\{\s*fuelbag\b', re.I)
_REMAIN = re.compile(r'\{Remain\s+(' + _NUMBER + r')\s*\}')


def fuel_capacity(vfs, src, entry='', archive=None):
    """Return the configured litres, following relative chassis includes in order."""
    visited = set()
    capacity = None

    def visit(text, path):
        nonlocal capacity
        for match in _SOURCE.finditer(text):
            if match[1]:
                ref = match[1].lower().replace('\\', '/')
                key = posixpath.normpath(posixpath.join(posixpath.dirname(path), ref))
                key = key.lstrip('/').removeprefix('entity/')
                if key in visited or len(visited) >= 24 or key.startswith('../'):
                    continue
                visited.add(key)
                # A Workshop patch can replace an include used by a base .def.
                mounted = 'entity/' + key if 'entity/' + key in vfs.files else key
                if mounted in vfs.files:
                    data = vfs.read(mounted)
                elif archive and key in archive.NameToInfo:
                    data = archive.read(key)
                else:
                    continue
                visit(re.sub(r';[^\r\n]*', '', data.decode('latin1')), key)
                continue
            start = match.end()
            body = text[start:_end(text, start, match[0][0])-1]
            if match[0][0] == '(':
                fields = re.findall(r'\bfuel\s*\(\s*([^()]*)\)', body, re.I)
            else:
                fields = re.findall(r'\{\s*volume\s+([^{}]*)\}', body, re.I)
            if fields:
                value = fields[-1].strip()
                capacity = value if re.fullmatch(_NUMBER, value) and Decimal(value) > 0 else None

    try:
        visit(src, entry.lower().removeprefix('entity/'))
    except ValueError:
        return None
    return capacity


def _child(text, root, field):
    """Locate exactly one direct override, retaining its original byte offset."""
    pos = 0
    found = None
    for child in blocks(text, root):
        start = text.index(child, pos)
        pos = start + len(child)
        if re.match(r'\{' + field + r'\b', child):
            if found:
                return None
            found = child, start
    return found


def refuel(part, owner, target, buy):
    """Buy only the missing litres in an explicit chassis fuel override."""
    if owner[1] != 'Entity' or not re.fullmatch(_NUMBER, str(target)) or '{FuelBag' not in part:
        return part
    text = part
    root = owner[0][1:]
    offset = 0
    for field in ('Chassis', 'FuelBag', 'Remain'):
        found = _child(text, root, field)
        if not found:
            return part
        text, start = found
        offset += start
        root = field
    match = _REMAIN.fullmatch(text)
    if not match:
        return part
    current = Decimal(match[1])
    missing = Decimal(target) - current
    if missing <= 0:
        return part
    added = buy(missing)
    check(0 <= added <= missing, 'Invalid fuel amount.')
    if not added:
        return part
    level = format(Decimal(target) if added == missing else current + added, 'f')
    return part[:offset + match.start(1)] + level + part[offset + match.end(1):]
