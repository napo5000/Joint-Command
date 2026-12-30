"""Measure and arrange GoH interface XML. No game scripts or filesystem refs run here.

Geometry is in the view's own units. Renderers bind live content to element IDs
and share the returned rectangles with input handling. Element keys also cover
anonymous containers and repeated IDs (e.g. army_area).
"""
from math import ceil, isfinite


def number(node, name, default=0):
    try:
        value = float(node.get(name))
    except (AttributeError, TypeError, ValueError):
        return default
    return max(-32768, min(32768, value)) if isfinite(value) else default


def flag(node, *names, default=True):
    found = False
    for name in names:
        value = node.get(name)
        if value is None:
            value = node.find(name[0].upper()+name[1:])
            if value is not None:
                value = value.get('value')
        if value is not None:
            found = True
            if value.strip().lower() in ('0', 'no', 'false', 'hidden', 'collapsed'):
                return False
    return found or default


def padding(node):
    pad = node.find('Insets')
    all_sides = number(pad, 'all')
    return tuple(number(pad, side, all_sides) for side in ('left', 'top', 'right', 'bottom'))


def _children(node):
    # Children, Content and HeaderContent are structural, Text, Hint etc. aren't.
    for child in node:
        if child.tag in ('Content', 'Children', 'HeaderContent', 'ExtraDialog', 'Header'):
            yield from child
        elif child.tag == 'Tab' or node.tag in ('Tab', 'Layout') or child.tag.endswith('Panel'):
            yield child


def _limit(v, low, high):
    return min(max(low, v), max(low, high))


def _distribute(space, weights, mins, maxes):
    """Proportional split, redistributing the excess of capped columns."""
    floor = sum(mins)
    if floor >= space:
        return [space*m/max(1, floor) for m in mins]
    active = set(range(len(weights)))
    allocation = [0]*len(weights)
    while active:
        total = sum(weights[i] for i in active)
        share = {i: space*(weights[i]/total if total else 1/len(active)) for i in active}
        # Satisfy floors before ceilings. E.g. a fixed-width inspector alongside
        # a percentage column needs its width reserved before splitting the rest.
        fixed = {i: mins[i] for i in active if share[i] < mins[i]}
        if not fixed:
            fixed = {i: maxes[i] for i in active if share[i] > maxes[i]}
        if not fixed:
            fixed = share
        for i, size in fixed.items():
            allocation[i] = size
            space -= size
            active.remove(i)
    return allocation


def _offset(align, extra):
    return max(0, extra) * {'center': .5, 'bottom': 1, 'right': 1, 'end': 1}.get(align, 0)


def _shape(node, n):
    cols = int(number(node, 'cols'))
    rows = int(number(node, 'rows'))
    cols = min(n, max(1, cols if cols > 0 else ceil(n/max(1, rows))))
    return cols, max(rows, ceil(n/cols))


class Layout:
    def __init__(self, root):
        self.root = root
        for i, node in enumerate(root.iter()):
            if i >= 12000:
                raise ValueError('Too many elements in a GoH menu.')
            node.tag = node.tag.rsplit('}', 1)[-1]

    def measure(self, sizes=None, hidden=(), measure=None):
        self._sizes = sizes or {}
        self._hidden = set(hidden)
        self._measure = measure
        self._nodes = {}
        self.preferred = {}
        self.disabled = set()
        self._limits = {}
        self._modes = {}
        self.boxes = {}
        return self._read(self.root, 0, True) or (0, 0)

    def arrange(self, width, height, sizes=None, hidden=(), measure=None):
        self.measure(sizes, hidden, measure)
        if self.root in self._nodes:
            self._place(self.root, 0, 0, max(0, width), max(0, height))
        return self.boxes

    def _read(self, node, depth, enabled):
        if depth > 96:
            raise ValueError('GoH menu nesting exceeds 96 levels.')
        key = node.get('id')
        if node in self._hidden or key in self._hidden or not flag(node, 'visible', 'visibility'):
            return None
        enabled = enabled and flag(node, 'enable', 'enabled', 'active')
        if not enabled:
            self.disabled.add(node)
            if key:
                self.disabled.add(key)
        children = [c for c in _children(node) if self._read(c, depth+1, enabled) is not None]
        self._nodes[node] = children
        mode = node.get('layout', node.tag.removesuffix('Panel')).lower()
        self._modes[node] = mode
        lo, hi = node.find('MinSize'), node.find('MaxSize')
        lower = tuple(max(0, number(lo, k)) for k in 'xy')
        upper = tuple(max(lower[i], number(hi, k, 32768)) for i, k in enumerate('xy'))
        self._limits[node] = lower, upper
        natural = self._natural(node, mode, children) if children else (0, 0)
        size = self._sizes.get(node, self._sizes.get(key))
        if size is None and self._measure:
            size = self._measure(node)
        l, t, r, b = padding(node)
        pref, exact = node.find('PreferredSize'), node.find('Size')
        dims = []
        for i, k in enumerate('xy'):
            value = natural[i] + (l+r, t+b)[i]
            if size:
                value = max(value, size[i])
            value = number(exact, k, number(pref, k, value))
            dims.append(_limit(value, lower[i], upper[i]))
        self.preferred[node] = tuple(dims)
        return self.preferred[node]

    def _natural(self, node, mode, children):
        sizes = [self.preferred[c] for c in children]
        w, h = map(max, zip(*sizes))
        if mode in ('flow', 'percent', 'wrap', 'scrollablewrap'):
            vertical = mode in ('flow', 'percent') and node.get('direction') != 'horizontal'
            gap = number(node, 'gap', number(node, 'hgap'))*(len(sizes)-1)
            if vertical:
                h = sum(s[1] for s in sizes)+gap
            else:
                w = sum(s[0] for s in sizes)+gap
        elif mode == 'grid':
            cols, rows = _shape(node, len(sizes))
            w, h = cols*w+(cols-1)*number(node, 'hgap'), rows*h+(rows-1)*number(node, 'vgap')
        elif mode == 'dock':
            w = h = 0
            for child in reversed(self._dock_order(children)):
                x, y = self.preferred[child]
                side = child.get('placement')
                if side in ('top', 'bottom'):
                    h += y+(number(node, 'vgap') if h else 0)
                    w = max(w, x)
                elif side in ('left', 'right'):
                    w += x+(number(node, 'hgap') if w else 0)
                    h = max(h, y)
                else:
                    w, h = max(w, x), max(h, y)
        elif mode == 'frameview':
            h = sum(s[1] for s in sizes)
        return w, h

    @staticmethod
    def _dock_order(children):
        return sorted(children, key=lambda c: c.get('placement') not in ('top','bottom','left','right'))

    def _place(self, node, x, y, w, h):
        maxw, maxh = self._limits[node][1]
        x += max(0, w-maxw)/2
        y += max(0, h-maxh)/2
        w, h = max(0, min(w, maxw)), max(0, min(h, maxh))
        rect = (round(x), round(y), round(x+w)-round(x), round(y+h)-round(y))
        self.boxes[node] = rect
        if node.get('id'):
            self.boxes[node.get('id')] = rect
        children = self._nodes[node]
        if not children:
            return
        l, t, r, b = padding(node)
        x, y, w, h = x+l, y+t, max(0, w-l-r), max(0, h-t-b)
        mode = self._modes[node]
        if mode in ('flow', 'percent'):
            self._line(node, children, x, y, w, h, mode == 'percent')
        elif mode == 'dock':
            for c in self._dock_order(children):
                cw, ch = self.preferred[c]
                side = c.get('placement')
                if side in ('top','bottom'):
                    extent = min(h, ch)
                    self._place(c, x, y if side == 'top' else y+h-extent, w, extent)
                    used = min(h, max(0, extent+number(node, 'vgap')))
                    h -= used
                    if side == 'top':
                        y += used
                elif side in ('left','right'):
                    extent = min(w, cw)
                    self._place(c, x if side == 'left' else x+w-extent, y, extent, h)
                    used = min(w, max(0, extent+number(node, 'hgap')))
                    w -= used
                    if side == 'left':
                        x += used
                else:
                    self._place(c, x, y, w, h)
        elif mode == 'grid':
            cols, rows = _shape(node, len(children))
            gx, gy = number(node, 'hgap'), number(node, 'vgap')
            cw, ch = max(0,(w-(cols-1)*gx)/cols), max(0,(h-(rows-1)*gy)/rows)
            for i, c in enumerate(children):
                self._place(c, x+(i%cols)*(cw+gx), y+(i//cols)*(ch+gy), cw, ch)
        elif mode in ('wrap','scrollablewrap'):
            dx = dy = line = 0
            for c in children:
                cw, ch = self.preferred[c]
                if dx and dx+cw > w:
                    dx = 0
                    dy += line+number(node, 'vgap')
                    line = 0
                self._place(c, x+dx, y+dy, min(w,cw), max(0,min(h-dy,ch)))
                dx += cw+number(node,'hgap')
                line = max(line,ch)
        else:
            headers = set(node.findall('./HeaderContent/*')+node.findall('./ExtraDialog/*')+
                          node.findall('./Header/*'))
            tabs = node.tag in ('FramedTabPanel','TabPanel') or node.find('ScrollableHeader') is not None
            height = max((self.preferred[c][1] for c in children if c in headers), default=0)
            height = min(h, max(0, number(node.find('HeaderHeight'), 'value',
                         number(node.find('ScrollableHeader'), 'height', max(height, 32 if tabs else 0)))))
            for c in children:
                loc = c.find('Location')
                if loc is not None or mode in ('none', 'relative'):
                    cw, ch = self.preferred[c]
                    if mode == 'relative':
                        cw, ch = w*number(node, 'hpercent', 1), h*number(node, 'vpercent', 1)
                    ax = loc.get('x') if loc is not None else node.get('halign')
                    ay = loc.get('y') if loc is not None else node.get('valign')
                    dx = number(loc, 'x', _offset(ax, w-cw))
                    dy = number(loc, 'y', _offset(ay, h-ch))
                    self._place(c, x+dx, y+dy, min(cw,w), min(ch,h))
                elif c in headers:
                    cw = min(w,self.preferred[c][0]) if c.get('placement') in ('right','left') else w
                    self._place(c, x+_offset(c.get('placement'),w-cw), y, cw, height)
                else:
                    self._place(c, x, y+height, w, h-height)

    def _line(self, node, children, x, y, w, h, percent):
        axis = int(node.get('direction') != 'horizontal')
        align = node.get('valign' if axis else 'halign')
        cross = node.get('halign' if axis else 'valign')
        length, breadth = (h,w) if axis else (w,h)
        gap = number(node, 'gap')
        room = max(0, length-gap*(len(children)-1))
        preferred = [self.preferred[c][axis] for c in children]
        low = [self._limits[c][0][axis] for c in children]
        high = [self._limits[c][1][axis] for c in children]
        if percent:
            weights = [max(0,number(c, 'percent')) for c in children]
            free = max(0,1-sum(weights))/max(1,weights.count(0))
            sizes = _distribute(room, [weight or free for weight in weights], low, high)
        elif sum(preferred) > room or align == 'stretch':
            sizes = _distribute(room, preferred, low, high)
        else:
            sizes = preferred
        offset = _offset(align, room-sum(sizes))
        if flag(node, 'justify', default=False) and len(children)>1:
            gap += max(0,room-sum(sizes))/(len(children)-1)
            offset = 0
        for c, size in zip(children, sizes):
            depth = breadth if percent or cross == 'stretch' else min(breadth, self.preferred[c][1-axis])
            shift = _offset(cross,breadth-depth)
            if axis:
                self._place(c, x+shift, y+offset, depth, size)
            else:
                self._place(c, x+offset, y+shift, size, depth)
            offset += size+gap
