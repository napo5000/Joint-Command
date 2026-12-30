"""Read only foreground game pixels. Click only recognized game controls."""
import asyncio
import re
from concurrent.futures import ThreadPoolExecutor
from handoff import Panel, selected, recipient
import numpy as np
from PIL import Image, ImageGrab
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
from time import monotonic
from goh_window import user,bind,game,game_started,game_windows,launch_game
from contextlib import contextmanager


@contextmanager
def physical_pixels():
    # System-aware Tk and the game may be on differently scaled monitors.
    # PIL desktop capture and pointer events need one physical coordinate space.
    change=user.SetThreadDpiAwarenessContext
    change.argtypes=[ct.c_void_p]
    change.restype=ct.c_void_p
    old=change(-4)
    if not old:
        raise ct.WinError(ct.get_last_error())
    try:
        yield
    finally:
        change(old)


cursor = bind(user, 'GetCursorPos', wt.BOOL, ct.POINTER(wt.POINT))
move = bind(user, 'SetCursorPos', wt.BOOL, ct.c_int, ct.c_int)
key = bind(user, 'GetAsyncKeyState', ct.c_short, ct.c_int)


def pointer():
    p = wt.POINT()
    if not cursor(ct.byref(p)):
        raise RuntimeError('Cannot read pointer')
    return p.x, p.y



async def recognize(im, exact=False):
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
    from winrt.windows.security.cryptography import CryptographicBuffer
    scale=min(1,2600/im.width)
    if scale<1:
        im=im.resize((2600,round(im.height*scale)))
    engine=OcrEngine.try_create_from_language(Language('en-US'))
    buf=CryptographicBuffer.create_from_byte_array(im.convert('RGBA').tobytes('raw','BGRA'))
    bitmap=SoftwareBitmap.create_copy_from_buffer(buf,BitmapPixelFormat.BGRA8,*im.size)
    result=await engine.recognize_async(bitmap)
    lines={}
    for line in result.lines:
        boxes=[w.bounding_rect for w in line.words]
        if not boxes:
            continue
        rect=boxes[0]
        lines.setdefault(line.text.strip().casefold() if exact else normal(line.text),[]).append((round((rect.x+rect.width/2)/scale),
                                                       round((rect.y+rect.height/2)/scale)))
    return lines


def normal(text):
    return re.sub('[^a-z0-9]','',text.lower())


def menu_action(lines,target,selected=False):
    # OCR reports the row text, not which row is highlighted. The host must
    # verify the selection and press Load, even after a successful row click.
    if selected or not target:
        return
    controls={}
    for text,points in lines.items():
        controls.setdefault(normal(text),[]).extend(points)
    def one(name):
        values=controls.get(name,[])
        return values[0] if len(values)==1 else None
    if any(k in controls for k in ('overwrite','confirm','yes','cancel','resupply','startbattle')):
        return
    if 'load' in controls or 'delete' in controls:
        # Only menu controls tolerate OCR punctuation and spacing differences.
        # Also reject two distinct visible titles that normalize to one key.
        title=target.strip().casefold()
        name=normal(title)
        matches=lines.get(title,[])
        if (one('load') and ('delete' in controls or 'loadconquest' in controls)
                and name and name not in ('load','delete','loadconquest','back','save','exit')
                and one(name) and len(matches)==1):
            return 'select',matches[0]
        return
    if one('loadconquest') and 'createconquest' in controls:
        return 'list',one('loadconquest')
    if one('conquestdynamiccampaign') and ('skirmish' in controls or 'campaign' in controls):
        return 'conquest',one('conquestdynamiccampaign')
    if one('singleplayer') and 'multiplayer' in controls and 'options' in controls:
        return 'single',one('singleplayer')


def screenshot(f,strip=False):
    _,_,x,y,w,h=f
    dx=max(0,w-max(340,round(w*.28))) if strip else 0
    return ImageGrab.grab(bbox=(x+dx,y,x+w,y+h),all_screens=True),dx


def click(f,point,original):
    if game()!=f or pointer()!=original or any(key(k)<0 for k in (1,2,16,17,18,27)):
        return False
    xy=point[0]+f[2],point[1]+f[3]
    if not move(*xy) or pointer()!=xy or game()!=f:
        return False
    user.mouse_event(2,0,0,0,0)
    user.mouse_event(4,0,0,0,0)
    return True


class Transfer:
    """Only the host drives the local UI. Requests are derived from the prepared army."""
    def __init__(self,root):
        self.root=root
        self.worker=ThreadPoolExecutor(max_workers=1)
        self.clear()

    def clear(self):
        self.battle=''
        self.target=''
        self.actions=set()
        self.job=None
        self.panel=None
        self.step='idle'
        self.expected=None
        self.last=0
        self.next_scan=0
        self.warning=''
        self.menu_notice=''

    def open_save(self,name):
        self.clear()
        self.target=name.strip('"')
        self.until=monotonic()+180
        self.job=None
        self.actions=set()

    def start(self,battle,host_army,guest_army,display):
        self.clear()
        self.battle=battle
        self.display=display.strip().casefold()
        if len(self.display)<3:
            self.warning='No unambiguous Steam display name. Use the game’s exchange menu.'
            return
        try:
            self.panel=Panel(self.root(),host_army,guest_army)
        except (OSError,KeyError,ValueError):
            self.warning='Game icons unavailable. Use the game’s exchange menu.'
            return
        if not self.panel.entries:
            self.panel=None
            self.warning='No distinct ally icons. Use the game’s exchange menu for this roster.'

    def stop(self,reason):
        self.clear()
        self.warning=reason

    def tick(self):
        with physical_pixels():
            self._tick()

    def _tick(self):
        if not self.panel and not self.target:
            return
        f=game()
        if key(27)<0:
            self.stop('Automatic actions stopped.')
            return
        pos=pointer()
        now=monotonic()
        if self.step!='idle':
            if self.expected!=(f,pos) or any(key(k)<0 for k in (1,2,16,17,18)):
                return self.stop('Transfer interrupted. Check the selected squad.')
            if now>self.deadline:
                return self.stop('Transfer timed out. Check the selected squad.')
            if now>=self.last:
                self.advance(f,pos)
            return
        if not f or self.expected!=(f,pos):
            self.expected=f,pos
            self.last=now+.55
            self.job=None
            return
        if any(key(k)<0 for k in (1,2,16,17,18)):
            self.job=None
            self.last=now+.55
            return
        if self.target and now>self.until:
            self.target=''
            self.job=None
        if now<self.last or not (self.panel or self.target):
            return
        if self.job:
            if not self.job.done():
                return
            job,self.job=self.job,None
            action=menu_action(job.result(),self.target)
            if action and action[0] not in self.actions and click(f,action[1],pos):
                self.actions.add(action[0])
                if action[0]=='select':
                    self.menu_notice=f'Check that "{self.target}" is selected, then press Load in the game.'
                    self.warning=self.warning or self.menu_notice
                    self.target=''
            self.last=now+1
            return
        if now<self.next_scan:
            return
        self.next_scan=now+1
        im,_=screenshot(f)
        if self.panel:
            screen=np.asarray(im.convert('L'))
            bar=self.panel.bar(screen)
            if bar:
                self.target=''
                if self.warning==self.menu_notice:
                    self.warning=''
                hit=self.panel.find(screen,bar[2])
                if hit:
                    self.begin(f,pos,hit,bar,now)
                return
        if self.target:
            self.job=self.worker.submit(asyncio.run,recognize(im,exact=True))

    def begin(self,f,pos,hit,bar,now):
        _,_,(x,y,w,h),_,_=hit
        self.button=bar[1]
        self.scale=bar[2]
        self.hit=hit
        if click(f,(x+w//2,y+h//2),pos):
            self.expected=f,pointer()
            self.step='hover'
            self.deadline=now+8
            self.last=monotonic()+.22

    def advance(self,f,pos):
        if self.step=='hover':
            if game()!=f or not move(f[2]+self.button[0],f[3]+self.button[1]):
                return self.stop('Could not reach the exchange menu.')
            self.expected=f,pointer()
            self.step='verify'
            self.last=monotonic()+.32
            return
        im,_=screenshot(f)
        screen=np.asarray(im.convert('L'))
        w,h=im.size
        start=max(0,w-round(w*.36))
        crop=im.crop((start,0,w,round(h*.55)))
        if self.step in ('verify','recipient') and self.panel.possible_host(screen,self.hit[2],self.scale):
            return self.stop('This could be a host squad. No transfer sent.')
        if self.step=='verify':
            if not selected(self.hit,screen):
                return self.stop('Squad selection could not be confirmed. No transfer sent.')
            self.prior=asyncio.run(recognize(crop,True))
            if not click(f,self.button,pos):
                return self.stop('Transfer interrupted.')
            self.step='recipient'
            self.last=monotonic()+.45
        elif self.step=='recipient':
            hit=recipient(asyncio.run(recognize(crop,True)),self.prior,self.display)
            if not hit or not selected(self.hit,screen):
                return self.stop('Could not verify the selected squad and ally. No transfer sent.')
            if not click(f,(hit[0]+start,hit[1]),pos):
                return self.stop('Transfer interrupted.')
            self.expected=f,pointer()
            self.step='confirm'
            self.last=monotonic()+.9
        elif self.step=='confirm':
            if selected(self.hit,screen):
                return self.stop('The squad still appears selected. Check ownership in game.')
            self.panel.remaining[self.hit[1]]-=1
            if not any(self.panel.remaining.values()):
                self.panel=None
            self.step='idle'
            self.next_scan=monotonic()+.7
