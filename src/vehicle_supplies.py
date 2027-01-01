"""Engineer resources and mobile supply-zone points stored outside item boxes."""
from decimal import Decimal
from functools import cache
import re

from conquest import blocks
from human_supplies import _body, _one, _text
from unit_pricing import _arguments, _definitions, _end, _substitute


_NUMBER = r'(?:\d+(?:\.\d*)?|\.\d+)'
_OWNER = re.compile(r'\{(Human|Entity) "([^"]+)" (0x[\da-fA-F]+)\b')
_ZONE = r'\{\s*extender\s+"supply_zone"'


def _rate(costs, group, field):
    price = re.fullmatch('(' + _NUMBER + r')\s+AP', _one(_one(costs, group), field), re.I)
    return price[1] if price and Decimal(price[1]) > 0 else None


class SupplyCatalog:
    def __init__(self, vfs, properties, rules, data):
        self.limits = {}
        meters = rules['supply_meters'] = {'limits': self.limits}

        @cache
        def source(key):
            if key in vfs.files:
                return _text(vfs.read(key))
            if properties and key in properties.NameToInfo:
                return _text(properties.read(key))
            return ''

        @cache
        def presets(key):
            raw = source(key)
            if 'supply_zone' not in raw.lower():
                return {}
            return {k: v for k, v in _definitions(raw)[0].items() if re.search(_ZONE, v, re.I)}

        self.presets = presets
        try:
            costs = _body(data, r'\{\s*resupplycost\b')
            meters['resupply'] = _rate(costs, 'vehicles', 'resupply')
            meters['mechanic'] = _rate(costs, 'human', 'mechanic')
            # The save stores the raw resource pool. Breed perks scale usable
            # build points, not the serialized maximum or current value.
            human = _body(source('properties/human.ext'), r'\{\s*extender\s+"resources"')
            maximum = _one(_one(human, 'resources'), 'max')
            if re.fullmatch(_NUMBER, maximum) and Decimal(maximum) > 0:
                meters['human_max'] = maximum
        except ValueError:
            pass  # Unsupported definitions never set a refill target.

    def add_vehicle(self, name, src):
        try:
            definitions = {}
            for ref in re.findall(r'\(\s*include\s+"(/properties/[^"]+\.inc)"', src, re.I):
                definitions.update(self.presets(ref[1:].lower()))
            if '(define' in src:
                local, src = _definitions(src)
                definitions.update(local)
            zones = [src] if re.search(_ZONE, src, re.I) else []
            for call in re.finditer(r'\(\s*"([^"]+)"', src):
                body = definitions.get(call[1])
                if body and re.search(_ZONE, body, re.I):
                    end = _end(src, call.end(), '(')
                    zones.append(_substitute(body, _arguments(src[call.end():end-1])))
            if len(zones) == 1:
                limit = _one(_body(zones[0], _ZONE), 'limit')
                # Zero means unlimited. Ambiguous or unresolved limits are skipped.
                if re.fullmatch(r'[1-9]\d{0,8}', limit):
                    self.limits[name.lower()] = int(limit)
        except ValueError:
            return


def _current(part, owner):
    """Find one direct current field, preserving nested state and unrelated meters."""
    human = owner[1] == 'Human'
    path = ['Extender "resources"', 'Resources'] if human else ['Extender "supply_zone"']
    root, offset, text = owner[0][1:], 0, part
    for field in (*path, 'current'):
        matches = []
        cursor = 0
        for child in blocks(text, root):
            start = text.index(child, cursor)
            cursor = start + len(child)
            if re.match(r'\{' + field + r'(?=\s|\})', child, re.I):
                matches.append((start, child))
        if len(matches) != 1:
            return None
        start, child = matches[0]
        offset += start
        root, text = child[1:len(field)+1], child
    match = re.fullmatch(r'\{current\s+(' + _NUMBER + r')\s*\}', text, re.I)
    if match:
        return offset + match.start(1), offset + match.end(1), Decimal(match[1])


def refill_meters(parts, ids, rules, *, budget=None):
    """Buy whole points up to the AP budget. Preserve fractional saved balances."""
    meters = rules.get('supply_meters', {})
    result = parts.copy()
    spent = Decimal(0)
    for i, part in enumerate(parts):
        if not (owner := _OWNER.match(part)) or owner[3] not in ids or '{current' not in part.lower():
            continue
        human = owner[1] == 'Human'
        cap = meters.get('human_max') if human else meters.get('limits', {}).get(owner[2].lower())
        price = meters.get('mechanic' if human else 'resupply')
        if not cap or not price:
            continue
        try:
            field = _current(part, owner)
        except ValueError:
            continue
        if not field:
            continue
        start, end, current = field
        missing, rate = Decimal(cap) - current, Decimal(price)
        if missing <= 0 or rate <= 0:
            continue
        if budget is not None and missing * rate > budget - spent:
            missing = (budget - spent) // rate
        if missing > 0:
            spent += missing * rate
            result[i] = part[:start] + format((current + missing).normalize(), 'f') + part[end:]
    return spent, result
