"""Conquest unit definitions and MP rules from the mounted game tables."""
from ctypes import c_float
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
import math
import re


_DEFINE = re.compile(r'\(\s*define\s+"([^"]+)"', re.I)
_QUOTED = r'"(?:[^"\\]|\\.)*"'
_PARENS = re.compile(_QUOTED+r'|[()]')
_BRACES = re.compile(_QUOTED+r'|[{}]')
_ARGUMENT = re.compile(r'\b(\w+)\s*\(')
_CALL = re.compile(r'\(\s*"([^"]+)"|'+_QUOTED)
_ENTRY = re.compile(r'\{\s*"([^"]+)"|\(\s*"([^"]+)"|'+_QUOTED)
_FIELD = re.compile(r'\{\s*(?:"([^"]+)"|([\w.-]*))|'+_QUOTED)
_SALE_FLAGS = ('not_for_sale', 'not_for_player_sale')
_KEYS = {'cost','cp','round_multiple','squad_cost_factor','content','button','tags','score','cw','info',
         *_SALE_FLAGS}
_NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)')
_EXPR = re.compile(r'\(\s*([+*/-])\s+')
_SPACE = re.compile(r'\s*')
_MAX_EXPANSION = 1_000_000


def _end(text, start, opening):
    """Return the offset after a balanced group, skipping quoted content."""
    depth = 1
    tokens = _PARENS if opening == '(' else _BRACES
    for token in tokens.finditer(text, start):
        if token[0] == opening:
            depth += 1
        elif token[0] in (')', '}'):
            depth -= 1
            if not depth:
                return token.end()
    raise ValueError('Unclosed Conquest group '+opening)


def _definitions(text):
    definitions = {}
    entries = []
    end = 0
    while start := _DEFINE.search(text, end):
        entries.append(text[end:start.start()])
        end = _end(text, start.end(), '(')
        definitions[start[1]] = text[start.end():end-1]
    entries.append(text[end:])
    return definitions, '\n'.join(entries)


def _substitute(value, args):
    # Bound replacement growth before constructing the expanded string.
    size = len(value)

    def replace(match):
        nonlocal size
        replacement = args.get(match[1], match[0])
        size += len(replacement)-len(match[0])
        if size > _MAX_EXPANSION:
            raise ValueError('Excessively large Conquest template')
        return replacement
    return re.sub(r'%(\w+)', replace, value)


def _arguments(text):
    args = {}
    pos = 0
    while arg := _ARGUMENT.search(text, pos):
        pos = _end(text, arg.end(), '(')
        args[arg[1]] = text[arg.end():pos-1].strip()
    return args


def _entries(text):
    pos = 0
    while entry := _ENTRY.search(text, pos):
        pos = entry.end()
        if entry[1]:
            pos = _end(text, pos, '{')
            yield entry[1], text[entry.end():pos-1]
        elif entry[2]:
            pos = _end(text, pos, '(')
            yield None, text[entry.start():pos]


def _expand(text, resolve, args):
    # Expand in source order. Aeternum passes whole fields via %d, and its
    # artillery wrappers forward arguments to templates declaring the squad.
    parts = []
    pos = size = 0
    while call := _CALL.search(text, pos):
        if not call[1]:
            parts.append(text[pos:call.end()])
            pos = call.end()
            continue
        parts.append(text[pos:call.start()])
        pos = _end(text, call.end(), '(')
        params = _arguments(text[call.end():pos-1])
        args.update(params)
        template = _substitute(resolve(call[1]), params)
        size += len(template)
        if size > _MAX_EXPANSION:
            raise ValueError('Excessively large Conquest template '+call[1])
        parts.append(template)
    parts.append(text[pos:])
    return ''.join(parts)


def _groups(text):
    # Skip nested groups such as charge, whose fields aren't unit overrides.
    pos = 0
    while field := _FIELD.search(text, pos):
        pos = field.end()
        if field[1] or field[2] is not None:
            pos = _end(text, pos, '{')
            key = (field[2] or '').lower()
            if field[1] or key in _KEYS:
                yield field[1], key, text[field.end():pos-1].strip()


def _variants(text, identifier=None):
    """Separate named declarations, preserving surrounding field order."""
    defaults = {}
    fields = defaults
    name = None
    for variant, key, value in _groups(text):
        if variant:
            if name is not None:
                yield name, fields
            name = identifier or variant
            fields = defaults.copy()
            fields.update((k, v.strip('"')) for nested, k, v in _groups(value) if not nested)
        else:
            fields[key] = value.strip('"')
    yield name or identifier, fields


def _number(value):
    if _NUMBER.fullmatch(value):
        return Decimal(value)
    # Binary SDL prefix arithmetic only. Keep Decimal until Price.total.
    def parse(pos, depth):
        pos = _SPACE.match(value, pos).end()
        if literal := _NUMBER.match(value, pos):
            return Decimal(literal[0]), literal.end()
        expr = _EXPR.match(value, pos)
        if not expr or depth >= 32:
            raise ValueError('Unsupported Conquest price expression')
        a, pos = parse(expr.end(), depth+1)
        if not value[pos:pos+1].isspace():
            raise ValueError('Missing Conquest operand separator')
        b, pos = parse(pos, depth+1)
        pos = _SPACE.match(value, pos).end()
        if value[pos:pos+1] != ')':
            raise ValueError('Unclosed Conquest price expression')
        if expr[1] == '+':
            result = a+b
        elif expr[1] == '-':
            result = a-b
        elif expr[1] == '*':
            result = a*b
        elif b:
            result = a/b
        else:
            raise ValueError('Division by zero in Conquest price')
        return result, pos+1

    result, pos = parse(0, 0)
    if _SPACE.match(value, pos).end() != len(value):
        raise ValueError('Trailing data in Conquest price expression')
    return result


@dataclass(frozen=True)
class Price:
    base: Decimal
    factor: Decimal
    multiple: Decimal

    def total(self, members):
        if self.multiple <= 0:
            return self.base + sum(cost*count for cost,count in members)*self.factor
        # GoH uses float32 for each product and addition, then fmodf on
        # the final total. A tiny positive remainder advances a whole step.
        # Keep one product per content token, including its repetition count.
        factor=c_float(self.factor).value
        step=c_float(self.multiple).value
        subtotal=0.0
        for cost,count in members:
            scaled=c_float(c_float(cost).value*factor).value
            subtotal=c_float(subtotal+c_float(scaled*count).value).value
        total=c_float(subtotal+c_float(self.base).value).value
        if not step or not math.isfinite(total) or not math.isfinite(step):
            raise ValueError('Conquest price outside the supported range')
        remainder=math.fmod(total,step)
        steps=round((total-remainder)/step) + bool(remainder)
        return steps*self.multiple


@dataclass
class Unit:
    name: str
    raw: str
    macro: str
    args: dict
    content: str
    price: Price | None
    cp: Decimal
    button: str
    restricted: bool = False


class UnitTable:
    def __init__(self, text):
        definitions, entries = _definitions(text)
        resolving = set()

        @cache
        def resolve(name):
            if name in resolving or len(resolving) >= 32:
                raise ValueError('Circular or excessively nested Conquest template '+name)
            resolving.add(name)
            expanded = _expand(definitions.get(name, ''), resolve, {})
            resolving.remove(name)
            return expanded

        self.soldiers = {}
        self.chassis = {}
        self.metadata = {}
        self.units = []
        for identifier, raw in _entries(entries):
            call = re.search(r'\(\s*"([^"]+)"', raw)
            macro = call[1] if call else ''
            args = {}
            expanded = _expand(raw, resolve, args)
            if 'side2' in args and 'side' not in args:
                args['side'] = args['side2']
            # A template can declare multiple named variants. Each has its
            # own overrides, member list and faction suffix.
            for name, fields in _variants(expanded, identifier):
                self._register(name, raw, macro, args.copy(), fields, definitions)

    def _register(self, name, raw, macro, args, fields, definitions):
        if not name and 'name' in args and 'side' in args:
            name = args['name']+'('+args['side']+')'
        if not name or '%' in name:
            return
        content = fields.get('content', '')
        # Some rosters inline the whole entry, including nested charge
        # fields. Their only side identifier is the suffix on the ID.
        suffix = re.search(r'\(([\w-]+)\)$',name)
        if content and suffix and 'side' not in args:
            args['side'] = suffix[1]
        self.metadata[name.lower()] = {k: fields[k] for k in ('tags','cw','score','info') if k in fields}
        try:
            cp = _number(fields.get('cp', args.get('cp') or '1'))
            price = Price(_number(fields.get('cost', args.get('cost') or '0')),
                          _number(fields.get('squad_cost_factor', '0')),
                          _number(fields.get('round_multiple', '0')))
            if price.base < 0 or price.factor < 0:
                price = None
        except ValueError:
            # Never substitute a free member for an unreadable declaration.
            cp, price = 0, None
        if name.lower().startswith('mp/'):
            valid = price and (not macro or macro in definitions)
            self.soldiers[name.lower()] = (price.base, cp) if valid else None
            return
        if '*' in content.split() or not content and ('cost' in fields or 'cp' in fields):
            self.chassis[name.lower()] = (price.base, cp) if price else None
        if 'side' in args:
            button = fields.get('button', args.get('b', ''))
            restricted = any(fields.get(k) == '1' for k in _SALE_FLAGS)
            self.units.append(Unit(name, raw, macro, args, content, price, cp, button, restricted))
