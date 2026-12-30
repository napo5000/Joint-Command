"""Mounted Conquest research grids and personal research progression."""
from collections import defaultdict, deque
from decimal import Decimal
import math
import re

from conquest import check
from unit_pricing import _definitions, _number, _expand


_INCLUDE = re.compile(r'\(\s*include\s+"([^"]+)"\s*\)', re.I)
_EXPR = re.compile(r'\(\s*[+*/-]\s+[^()"]+\)')
_NODE = re.compile(r'\{\s*(tech\s+)?"([^"]+)"([^{}]*)\}', re.I)
_FIELD = re.compile(r'\s*(requires\s*"([^"]*)"|costs\s+(\S+)|position\s+(\S+)\s+(\S+))', re.I)


def _members(vfs, key, relative, used):
    # Valour's research_brit is declared in unit_research_uk.inc. Use the
    # file's faction, never the macro suffix or a unit's nationality.
    visited = set()
    members = {}

    def scan(path):
        if path in visited:
            return
        visited.add(path)
        raw = re.sub(r';[^\r\n]*', '', vfs.read(path).decode('latin1'))
        for ref in _INCLUDE.findall(raw):
            target = relative(path, ref)
            match = re.search(r'/unit_research_([\w-]+)\.inc$', target)
            if match:
                definitions = set()
                if target in vfs.files:
                    source = vfs.read(target).decode('latin1')
                    definitions.update(re.findall(r'\(\s*define\s+"([^"]+)"',
                                                  re.sub(r';[^\r\n]*', '', source), re.I))
                if not definitions or definitions & used:
                    members[match[1]] = None
            if target in vfs.files:
                scan(target)

    scan(key)
    return list(members)


def _templates(entries, definitions, used):
    resolving = set()
    resolved = {}

    def resolve(name):
        check(name in definitions, 'Missing research template '+name)
        check(name not in resolving and len(resolving) < 32, 'Circular research template '+name)
        used.add(name)
        if name not in resolved:
            resolving.add(name)
            resolved[name] = _expand(definitions[name], resolve, {})
            resolving.remove(name)
        return resolved[name]

    return _expand(entries, resolve, {})


def _node(body):
    # Prefix arithmetic is also used in forwarded column/row arguments.
    for _ in range(32):
        body, count = _EXPR.subn(lambda m: format(_number(m[0]), 'f'), body)
        if not count:
            break
    body = body.strip()
    fields = body.split()
    if len(fields) == 2:
        x, y = fields
        rp, requirements = '0', []
    else:
        rp = x = y = None
        requirements = []
        offset = 0
        while field := _FIELD.match(body, offset):
            if field[2] is not None:
                requirements.extend(field[2].split())
            elif field[3]:
                rp = field[3]
            else:
                x, y = field[4], field[5]
            offset = field.end()
        check(offset == len(body) and rp and x and y, 'Incomplete research rule')
    cost = _number(rp)
    position = [float(_number(x)), float(_number(y))]
    check(cost >= 0 and all(map(math.isfinite, position)), 'Invalid research cost or position')
    return dict(requires=requirements, rp=rp, pos=position)


def _aliases(names):
    aliases = {}
    for name in names:
        if aliases.setdefault(name.lower(), name) != name:
            aliases[name.lower()] = None
    return aliases


def read_grid(vfs, key, side, relative):
    definitions, entries = _definitions(vfs.text(key))
    used = set()
    tech = {}
    expanded = _templates(entries, definitions, used)
    for match in _NODE.finditer(expanded):
        upgrade, name, body = match.groups()
        try:
            check('%' not in match[0], 'Missing template argument')
            node = _node(body)
        except ValueError as exc:
            raise ValueError(f'{key} research {name}: {exc}') from exc
        if upgrade:
            node['upgrade'] = True
        # A positions entry provides a free root only without a rule.
        # Repeated full rules (Valour m7518) use the last declaration.
        if name not in tech or re.search(r'\bcosts\b', body, re.I):
            tech[name] = node
    aliases = _aliases(tech)
    for node in tech.values():
        node['requires'] = list(dict.fromkeys(
            req if req in tech else aliases.get(req.lower()) or req for req in node['requires']))
    return _members(vfs, key, relative, used) or [side], tech


def unlocked(tech, unavailable, units, rows, saved):
    known = set(re.findall(r'\{\s*"([^"]+)"\s*\}', saved))
    aliases = _aliases(tech)
    known.update(aliases[k.lower()] for k in tuple(known) if aliases.get(k.lower()))
    known.update(units.keys()-tech.keys())
    known.update('reinforcement_stage_'+str(s) for _,s,_ in rows if 2 <= s <= 5)
    dependents = defaultdict(list)
    waiting = {}
    ready = deque()
    for key, node in tech.items():
        # Stage I is already deployable. Additional stages require explicit
        # purchase even when priced at zero RP in the mounted campaign.
        if (key in known or key in unavailable or Decimal(node['rp']) or
                key.startswith('reinforcement_stage_') and key != 'reinforcement_stage_1'):
            continue
        missing = set(node['requires'])-known
        if not missing:
            ready.append(key)
        else:
            waiting[key] = len(missing)
            for req in missing:
                dependents[req].append(key)
    while ready:
        key = ready.popleft()
        known.add(key)
        for child in dependents[key]:
            waiting[child] -= 1
            if not waiting[child]:
                ready.append(child)
    return known


def plan(tech, unavailable, known, names):
    """Iterative postorder keeps long chains safe and shared costs unique."""
    order = []
    active = set()
    cost = Decimal(0)
    for name in names:
        stack = [(name, False)]
        while stack:
            key, finish = stack.pop()
            if key in known:
                continue
            check(key not in unavailable, 'Unavailable for recruitment with these rules: '+key)
            check(key in tech, 'Unresolved research prerequisite '+key)
            if finish:
                active.remove(key)
                known.add(key)
                order.append(key)
                price = Decimal(tech[key]['rp'])
                check(price.is_finite() and price >= 0, 'Invalid research cost for '+key)
                cost += price
            else:
                check(key not in active, 'Circular research prerequisite '+key)
                active.add(key)
                stack.append((key, True))
                stack.extend((req, False) for req in reversed(tech[key]['requires']))
    return order, cost
