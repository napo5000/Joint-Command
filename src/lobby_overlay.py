"""A non-activating, click-through Windows status strip over the host's game."""
import ctypes as ct
from ctypes import wintypes as wt
from time import monotonic_ns, monotonic

from PIL import Image, ImageDraw, ImageFont
from goh_window import bind, user, game_window, game_windows, foreground, minimized, show_window


def lobby_status(app):
    if app.role=='host' and app.round_id and not (app.waiting or app.returned):
        if getattr(app,'ready','')=='Prepared save changed':
            return 'Combined army changed. Check Joint Command'
        warning=getattr(getattr(app,'transfer',None),'warning','')
        if warning:
            return warning
        message=getattr(getattr(app,'transfer',None),'message','')
        if isinstance(message,str) and message and getattr(app.transfer,'message_until',0)>monotonic():
            return message
    if getattr(app,'reload_pending',None):
        return 'Load the prepared campaign...'
    if app.round_id and getattr(app,'merged_until',0)>monotonic() and not (app.waiting or app.returned):
        return 'Armies merged! Ally squads: '+', '.join(f'Stage {s} +{sum(guests)}' for s,_,*guests in app.plan if any(guests))
    if app.role != 'host' or app.round_id or app.waiting or app.returned:
        return None
    if getattr(app,'unsaved_path',None) and not app.local and app.detection_note:
        return 'Save now for co-op. If locked, deploy one cheap Stage I squad first'
    if getattr(app,'host_prompt',None) and not app.host_confirmed:
        return 'Use Build Army in Joint Command for your split budget'
    if getattr(app,'host_confirmed',None) and not app.invite and not app.net.connected:
        return 'Army ready. Create invitation in Joint Command'
    if not app.net.connected:
        return 'Waiting for player to join...' if app.invite else None
    if app.preparing:
        return 'Confirming armies...'
    if getattr(app,'planning_warning',''):
        return 'Cannot merge: '+app.planning_warning
    if app.other:
        if getattr(app,'managed',None) and app.local.path!=app.managed:
            return 'Ally ready. Preparing campaign...'
        return 'Ally ready. Return to main menu for automatic merge'
    return 'Player is building army...' if app.building else 'Player is joining...'


def strip(text, width, height, dots=3):
    scale = max(.72, min(2.5, width / 1920, height / 1080))
    font = ImageFont.truetype('bahnschrift.ttf', round(17 * scale))
    ready = text.startswith('Armies merged!')
    color = '#96e5a1' if ready else '#ff806d' if text.startswith('Cannot merge') else '#f5bf72'
    left = round(26 * scale)
    size = left + round(font.getlength(text) + 12 * scale), round(28 * scale)
    # Reserve all three dots so the strip never changes width mid-cycle.
    if text.endswith('...'):
        text = text[:-3] + '.' * dots
    image = Image.new('RGB', size, '#110f0c')
    draw = ImageDraw.Draw(image)
    mid = size[1] // 2
    r = round(4 * scale)
    x = round(13 * scale)
    draw.ellipse((x-r,mid-r,x+r,mid+r), fill=color)
    draw.text((left,mid), text, font=font, anchor='lm', fill=color if ready else '#fff2da')
    return image


gdi = ct.WinDLL('gdi32', use_last_error=True)
create = bind(user,'CreateWindowExW',wt.HWND,wt.DWORD,wt.LPCWSTR,wt.LPCWSTR,wt.DWORD,
              ct.c_int,ct.c_int,ct.c_int,ct.c_int,wt.HWND,wt.HMENU,wt.HINSTANCE,ct.c_void_p)
destroy = bind(user,'DestroyWindow',wt.BOOL,wt.HWND)
make_dc = bind(gdi,'CreateCompatibleDC',wt.HDC,wt.HDC)
make_bitmap = bind(gdi,'CreateBitmap',wt.HBITMAP,ct.c_int,ct.c_int,wt.UINT,wt.UINT,ct.c_void_p)
select = bind(gdi,'SelectObject',wt.HANDLE,wt.HDC,wt.HANDLE)
delete = bind(gdi,'DeleteObject',wt.BOOL,wt.HANDLE)
delete_dc = bind(gdi,'DeleteDC',wt.BOOL,wt.HDC)
update = bind(user,'UpdateLayeredWindow',wt.BOOL,wt.HWND,wt.HDC,ct.POINTER(wt.POINT),
              ct.POINTER(wt.SIZE),wt.HDC,ct.POINTER(wt.POINT),wt.DWORD,ct.c_void_p,wt.DWORD)
at_point = bind(user,'WindowFromPoint',wt.HWND,wt.POINT)
root_window = bind(user,'GetAncestor',wt.HWND,wt.HWND,wt.UINT)


class LobbyOverlay:
    def __init__(self):
        self.hwnd = self.last = None

    def close(self):
        if self.hwnd:
            destroy(self.hwnd)
        self.hwnd = self.last = None

    def tick(self, app):
        text = lobby_status(app)
        frame = None
        if text:
            front = foreground()
            frame = game_window(front)
            if not frame and front == root_window(app.winfo_id(), 2):
                games = [f for f in game_windows() if not minimized(f[0])]
                if len(games) == 1:
                    frame = games[0]
        if not frame or minimized(frame[0]) or frame[4] < 640 or frame[5] < 360:
            self.close()
            return
        hwnd,_,x,y,w,h = frame
        # Leave the FPS counter at the far left unobstructed.
        pos = wt.POINT(x + round(w * .031), y + round(h * .003))
        if root_window(at_point(pos), 2) not in (hwnd,self.hwnd):
            self.close()
            return
        now = monotonic_ns()
        if not self.last or self.last[1] != text:
            self.started = now
        dots = 1 + (now - self.started) // 400_000_000 % 3 if text.endswith('...') else 3
        if self.last == (frame,text,dots):
            return
        self.draw(strip(text,w,h,dots),pos)
        self.last = frame,text,dots

    def draw(self,image,pos):
        if not self.hwnd:
            # LAYERED | TRANSPARENT | NOACTIVATE | TOOLWINDOW | TOPMOST
            self.hwnd = create(0x080800A8,'STATIC','',0x80000000,0,0,0,0,None,None,None,None)
            if not self.hwnd:
                raise ct.WinError(ct.get_last_error())
        dc = make_dc(None)
        bitmap = make_bitmap(*image.size,1,32,image.tobytes('raw','BGRX'))
        old = select(dc,bitmap)
        try:
            blend = (ct.c_ubyte*4)(0,0,237,0)
            if not old or not update(self.hwnd,None,ct.byref(pos),ct.byref(wt.SIZE(*image.size)),
                                     dc,ct.byref(wt.POINT()),0,blend,2):
                raise ct.WinError(ct.get_last_error())
            show_window(self.hwnd,4)  # SW_SHOWNOACTIVATE
        finally:
            if old:
                select(dc,old)
            delete(bitmap)
            delete_dc(dc)
