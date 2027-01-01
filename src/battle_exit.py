"""Dismiss the single Exit button on a newly completed co-op scoreboard."""
import ctypes as ct
from ctypes import wintypes as wt
import time

import numpy as np
from PIL import ImageGrab

from goh_window import bind, game, user


def exit_button(image):
    """Locate the framed, centred result button across UI scales and aspect ratios."""
    width, height = image.size
    x0, y0 = width//4, height//2
    rgb = np.asarray(image.crop((x0, y0, width-x0, height)).convert('RGB'))
    r, g, b = np.moveaxis(rgb, 2, 0)
    gold = (r >= 95) & (g >= 68) & (r > g) & (b < .78*g)
    minimum = max(45, height//14)
    lines = []
    for y in np.flatnonzero(gold.sum(axis=1) >= minimum):
        edges = np.flatnonzero(np.diff(np.r_[False, gold[y], False]))
        for left, right in edges.reshape(-1, 2):
            span = right-left
            if minimum <= span <= .32*height and abs(left+right-gold.shape[1]) < .18*width:
                lines.append((int(y), int(left), int(right)))
    points = set()
    for i, (bottom, left, right) in enumerate(lines):
        span = right-left
        for top, l, h in reversed(lines[:i]):
            if bottom-top > .25*span:
                break
            if bottom-top < .155*span or max(abs(l-left), abs(h-right)) > 5:
                continue
            # Both vertical edges and a short caption must be visible. A
            # divider line or multiple buttons is not a result target.
            box = gold[top+3:bottom-2]
            if any(box[:, max(0,x-4):x+5].any(axis=1).mean() < .75 for x in (left,right)):
                continue
            text = box[:, left+span//4:right-span//4]
            if not .012 < text.mean() < .45:
                continue
            points.add((x0+(left+right)//2, y0+(top+bottom)//2))
    if points:
        x, y = next(iter(points))
        if all(max(abs(a-x), abs(b-y)) <= 5 for a,b in points):
            return x, y


cursor = bind(user, 'GetCursorPos', wt.BOOL, ct.POINTER(wt.POINT))
move = bind(user, 'SetCursorPos', wt.BOOL, ct.c_int, ct.c_int)
key = bind(user, 'GetAsyncKeyState', ct.c_short, ct.c_int)
dpi = bind(user, 'SetThreadDpiAwarenessContext', ct.c_void_p, ct.c_void_p)
at_point = bind(user, 'WindowFromPoint', wt.HWND, wt.POINT)


def click_exit(still_current):
    # Keep the desktop capture and the game's client area in physical pixels.
    previous = dpi(-4)
    if not previous:
        return False
    try:
        window = game()
        pos = wt.POINT()
        if not window or not cursor(ct.byref(pos)):
            return False
        hwnd, _, x, y, w, h = window
        if w < 640 or h < 360:
            return False
        point = exit_button(ImageGrab.grab((x,y,x+w,y+h), all_screens=True))
        if not point:
            return False
        target = wt.POINT(x+point[0], y+point[1])
        current = wt.POINT()
        if (not cursor(ct.byref(current)) or (current.x,current.y)!=(pos.x,pos.y)
                or any(key(k)<0 for k in (1,2,16,17,18,27))
                or game()!=window or at_point(target)!=hwnd or not still_current()):
            return False
        if not move(target.x,target.y):
            return False
        try:
            # Let the game process hover before dispatching the button press.
            time.sleep(.05)
            if (not cursor(ct.byref(current)) or (current.x,current.y)!=(target.x,target.y)
                    or any(key(k)<0 for k in (1,2,16,17,18,27))
                    or game()!=window or at_point(target)!=hwnd or not still_current()):
                return False
            user.mouse_event(2,0,0,0,0)
            try:
                time.sleep(.04)
            finally:
                user.mouse_event(4,0,0,0,0)
            time.sleep(.04)
            return True
        finally:
            if cursor(ct.byref(current)) and (current.x,current.y)==(target.x,target.y):
                move(pos.x,pos.y)
    finally:
        dpi(previous)


class Watch:
    """Only follow events appended after this machine joined a prepared round."""
    def __init__(self, home, round_id):
        self.log = home/'log'/'game.log'
        self.round_id = round_id
        self.offset = self.inode = self.next_check = self.deadline = 0
        self.playing = self.stopped = self.finishing = self.done = False
        self.scoreboard = self.clicked = False
        try:
            stat = self.log.stat()
            self.offset, self.inode = stat.st_size, stat.st_ino
        except OSError:
            pass

    def read(self, now):
        stat = self.log.stat()
        if self.inode != stat.st_ino or self.offset > stat.st_size:
            if self.playing:
                self.done = True
                return
            self.offset, self.inode = 0, stat.st_ino
        if stat.st_size == self.offset:
            return
        with self.log.open('rb') as stream:
            stream.seek(self.offset)
            for raw in stream:
                if not raw.endswith(b'\n'):
                    break
                self.offset += len(raw)
                line = raw.partition(b'] ')[2].strip()
                if line == b'GUI: Activate page page_scene_game_multi':
                    if self.finishing:
                        self.done = True
                        return
                    self.playing = True
                elif self.playing and line in (b'Game stopped', b'GameThreadStop'):
                    self.stopped = True
                elif line.startswith(b'GUI: Activate page '):
                    self.scoreboard = self.stopped and line == b'GUI: Activate page eGUI_PageGameResult'
                    if self.scoreboard and not self.finishing:
                        self.finishing, self.deadline = True, now+90
                    if self.playing and line == b'GUI: Activate page page_main':
                        self.done = True
                        return
                elif line.startswith(b'GUI: Close ') and line.endswith(b'eGUI_PageGameResult'):
                    self.scoreboard = False

    def poll(self, now):
        if now < self.next_check or self.done:
            return
        self.next_check = now+.4
        try:
            self.read(now)
            if self.finishing and now > self.deadline:
                self.done = True
            if self.done or not self.scoreboard or self.clicked:
                return
            def current():
                self.read(now)
                return self.scoreboard and not self.done
            self.clicked = click_exit(current)
        except (OSError, ValueError):
            # Unavailable log, minimized or protected display. Keep manual Exit usable.
            return
