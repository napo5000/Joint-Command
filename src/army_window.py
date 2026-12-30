"""Keep the Tk Build Army client area at 16:9 during Windows live resize."""
import ctypes as ct
from ctypes import wintypes as wt
from goh_window import bind, user, get_rect, monitor_from_window, get_monitor_info, MonitorInfo, fit_army

_controls=ct.WinDLL('comctl32')
_proc=ct.WINFUNCTYPE(wt.LPARAM,wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM,wt.WPARAM,wt.WPARAM)
_install=bind(_controls,'SetWindowSubclass',wt.BOOL,wt.HWND,_proc,wt.WPARAM,wt.WPARAM)
_remove=bind(_controls,'RemoveWindowSubclass',wt.BOOL,wt.HWND,_proc,wt.WPARAM)
_default=bind(_controls,'DefSubclassProc',wt.LPARAM,wt.HWND,wt.UINT,wt.WPARAM,wt.LPARAM)
_outer=bind(user,'GetWindowRect',wt.BOOL,wt.HWND,ct.POINTER(wt.RECT))


_gdi=ct.WinDLL('gdi32')
H,I,B=wt.HANDLE,ct.c_int,wt.BOOL
_get_dc=bind(user,'GetDC',H,H)
_release_dc=bind(user,'ReleaseDC',I,H,H)
_create_dc=bind(_gdi,'CreateCompatibleDC',H,H)
_bitmap=bind(_gdi,'CreateCompatibleBitmap',H,H,I,I)
_select=bind(_gdi,'SelectObject',H,H,H)
_delete=bind(_gdi,'DeleteObject',B,H)
_delete_dc=bind(_gdi,'DeleteDC',B,H)
_copy=bind(_gdi,'BitBlt',B,H,I,I,I,I,H,I,I,wt.DWORD)
_stretch=bind(_gdi,'StretchBlt',B,H,I,I,I,I,H,I,I,I,I,wt.DWORD)
_create=bind(user,'CreateWindowExW',H,wt.DWORD,wt.LPCWSTR,wt.LPCWSTR,wt.DWORD,I,I,I,I,H,H,H,H)
_destroy=bind(user,'DestroyWindow',B,H)
_position=bind(user,'SetWindowPos',B,H,H,I,I,I,I,wt.UINT)
_invalidate=bind(user,'InvalidateRect',B,H,ct.POINTER(wt.RECT),B)
_begin=bind(user,'BeginPaint',H,H,ct.c_void_p)
_end=bind(user,'EndPaint',B,H,ct.c_void_p)
SRCCOPY=0x00cc0020


class ResizePreview:
    """Stretch one client bitmap while the Windows sizing loop owns the mouse."""
    def __init__(self,parent):
        self.parent=parent
        self.overlay=self.dc=self.bitmap=self.old=None
        self.paint_proc=_proc(self.paint)

    def start(self):
        rect=wt.RECT()
        if not get_rect(self.parent,ct.byref(rect)):
            return False
        self.w,self.h=rect.right,rect.bottom
        src=_get_dc(self.parent)
        if not src:
            return False
        try:
            self.dc=_create_dc(src)
            self.bitmap=_bitmap(src,self.w,self.h)
            self.old=_select(self.dc,self.bitmap)
            if not self.old or not _copy(self.dc,0,0,self.w,self.h,src,0,0,SRCCOPY):
                self.close()
                return False
        finally:
            _release_dc(self.parent,src)
        # A disabled child covers the Tk client, including the research canvas.
        self.overlay=_create(0,'STATIC',None,0x48000000,0,0,self.w,self.h,self.parent,None,None,None)
        if not self.overlay or not _install(self.overlay,self.paint_proc,1,0):
            self.close()
            return False
        self.fit()
        return True

    def fit(self):
        rect=wt.RECT()
        if self.overlay and get_rect(self.parent,ct.byref(rect)):
            # SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOCOPYBITS
            _position(self.overlay,None,0,0,rect.right,rect.bottom,0x150)
            _invalidate(self.overlay,None,False)

    def paint(self,handle,msg,wparam,lparam,identifier,data):
        if msg==0x14:  # WM_ERASEBKGND
            return 1
        if msg==0x0f:  # WM_PAINT
            ps=ct.create_string_buffer(80)  # PAINTSTRUCT, Win64
            rect=wt.RECT()
            dc=_begin(handle,ps)
            try:
                if dc and get_rect(handle,ct.byref(rect)):
                    _stretch(dc,0,0,rect.right,rect.bottom,self.dc,0,0,self.w,self.h,SRCCOPY)
            finally:
                _end(handle,ps)
            return 0
        return _default(handle,msg,wparam,lparam)

    def close(self):
        if self.overlay:
            _remove(self.overlay,self.paint_proc,1)
            _destroy(self.overlay)
        if self.old:
            _select(self.dc,self.old)
        if self.bitmap:
            _delete(self.bitmap)
        if self.dc:
            _delete_dc(self.dc)
        self.overlay=self.dc=self.bitmap=self.old=None


def constrain(window):
    # Only this application's own Tk frame. Tk on Windows ignores wm aspect.
    hwnd=int(window.wm_frame(),0)
    minimum=window.min_units
    preview=ResizePreview(hwnd)
    window.resize_preview=preview

    @_proc
    def resize(handle,msg,edge,param,identifier,data):
        if msg==0x0214 and not window.sizing:  # WM_SIZING
            window.sizing=True
            if preview.overlay or preview.start():
                # Freeze Tk's backing canvas so it never repaints behind the preview.
                window.area.place_configure(relwidth=0,relheight=0,
                                            width=window.area.winfo_width(),height=window.area.winfo_height())
        if msg==0x0005 and preview.overlay:  # WM_SIZE
            result=_default(handle,msg,edge,param)
            preview.fit()
            return result
        if msg==0x0232 and window.sizing:  # WM_EXITSIZEMOVE
            window.sizing=False
            result=_default(handle,msg,edge,param)
            if preview.overlay:
                window.area.place_configure(width=0,height=0,relwidth=1,relheight=1)
            window.finish_resize()
            return result
        if msg not in (0x0214,0x0024):  # WM_SIZING, WM_GETMINMAXINFO
            return _default(handle,msg,edge,param)
        result=_default(handle,msg,edge,param)
        outer,client=wt.RECT(),wt.RECT()
        if not (_outer(handle,ct.byref(outer)) and get_rect(handle,ct.byref(client))):
            return result
        dx=outer.right-outer.left-client.right
        dy=outer.bottom-outer.top-client.bottom
        if msg==0x0024:
            info=MonitorInfo()
            info.size=ct.sizeof(info)
            if get_monitor_info(monitor_from_window(handle,2),ct.byref(info)):
                work=info.work
                w,h=fit_army(work.right-work.left-dx,work.bottom-work.top-dy)
                points=ct.cast(param,ct.POINTER(wt.POINT))
                points[1].x,points[1].y=w+dx,h+dy
                points[2].x=(work.left+work.right-w-dx)//2-info.monitor.left
                points[2].y=(work.top+work.bottom-h-dy)//2-info.monitor.top
            return result
        rect=wt.RECT.from_address(param)
        x=(rect.right-rect.left-dx)/16
        y=(rect.bottom-rect.top-dy)/9
        # For corners, project the pointer onto the resize diagonal.
        units=max(minimum,round(x if edge in (1,2) else y if edge in (3,6) else (256*x+81*y)/337))
        w,h=units*16+dx,units*9+dy
        if edge in (1,4,7):
            rect.left=rect.right-w
        else:
            rect.right=rect.left+w
        if edge in (3,4,5):
            rect.top=rect.bottom-h
        else:
            rect.bottom=rect.top+h
        return 1

    if _install(hwnd,resize,1,0):
        def detach():
            preview.close()
            _remove(hwnd,resize,1)
        return detach
