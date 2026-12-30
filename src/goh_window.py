"""Recognize the GOH process and bring its window forward on explicit launch."""
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path

user = ct.WinDLL('user32', use_last_error=True)
kernel = ct.WinDLL('kernel32', use_last_error=True)


def bind(lib, name, result, *args):
    f = getattr(lib, name)
    f.argtypes, f.restype = args, result
    return f


foreground = bind(user, 'GetForegroundWindow', wt.HWND)
get_pid = bind(user, 'GetWindowThreadProcessId', wt.DWORD, wt.HWND, ct.POINTER(wt.DWORD))
get_rect = bind(user, 'GetClientRect', wt.BOOL, wt.HWND, ct.POINTER(wt.RECT))
to_screen = bind(user, 'ClientToScreen', wt.BOOL, wt.HWND, ct.POINTER(wt.POINT))
open_proc = bind(kernel, 'OpenProcess', wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
get_path = bind(kernel, 'QueryFullProcessImageNameW', wt.BOOL, wt.HANDLE, wt.DWORD,
                wt.LPWSTR, ct.POINTER(wt.DWORD))
close = bind(kernel, 'CloseHandle', wt.BOOL, wt.HANDLE)


class MonitorInfo(ct.Structure):
    _fields_=[('size',wt.DWORD),('monitor',wt.RECT),('work',wt.RECT),('flags',wt.DWORD)]


monitor_from_window=bind(user,'MonitorFromWindow',wt.HANDLE,wt.HWND,wt.DWORD)
get_monitor_info=bind(user,'GetMonitorInfoW',wt.BOOL,wt.HANDLE,ct.POINTER(MonitorInfo))


def fit_army(width,height):
    """Largest complete 16:9 canvas inside the bounds."""
    units=max(1,min(width//16,height//9))
    return 16*units,9*units


def army_geometry(owner):
    """Size from the owner's display and center within its usable desktop."""
    info=MonitorInfo()
    info.size=ct.sizeof(info)
    monitor=monitor_from_window(owner.winfo_id(),2)  # MONITOR_DEFAULTTONEAREST
    if monitor and get_monitor_info(monitor,ct.byref(info)):
        screen,work=info.monitor,info.work
    else:
        screen=work=wt.RECT(0,0,owner.winfo_screenwidth(),owner.winfo_screenheight())
    width=(screen.right-screen.left)*3//4
    height=(screen.bottom-screen.top)*3//4
    width,height=fit_army(width,height)
    return width,height,(work.left+work.right-width)//2,(work.top+work.bottom-height)//2


def game_window(hwnd):
    pid = wt.DWORD()
    if not hwnd or not get_pid(hwnd, ct.byref(pid)):
        return None
    handle = open_proc(0x1000, False, pid.value)
    if not handle:
        return None
    try:
        buf, size = ct.create_unicode_buffer(2048), wt.DWORD(2048)
        if not get_path(handle, 0, buf, ct.byref(size)) or Path(buf.value).name.lower() != 'call_to_arms.exe':
            return None
    finally:
        close(handle)
    rect, pt = wt.RECT(), wt.POINT()
    if get_rect(hwnd, ct.byref(rect)) and to_screen(hwnd, ct.byref(pt)):
        return hwnd, pid.value, pt.x, pt.y, rect.right, rect.bottom


def game():
    return game_window(foreground())


window_callback = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
enumerate_windows = bind(user, 'EnumWindows', wt.BOOL, window_callback, wt.LPARAM)
visible = bind(user, 'IsWindowVisible', wt.BOOL, wt.HWND)
minimized = bind(user, 'IsIconic', wt.BOOL, wt.HWND)
show_window = bind(user, 'ShowWindow', wt.BOOL, wt.HWND, ct.c_int)
activate = bind(user, 'SetForegroundWindow', wt.BOOL, wt.HWND)
flash = bind(user, 'FlashWindow', wt.BOOL, wt.HWND, wt.BOOL)


def present_results(window):
    """Restore the commander window before requesting foreground activation."""
    window.deiconify()
    window.update_idletasks()
    hwnd=int(window.wm_frame(),0)
    if foreground()==hwnd or activate(hwnd):
        window.lift()
        window.focus_force()
    else:
        # Windows may keep a different foreground application active.
        # Let the player see that their results are ready in the taskbar.
        flash(hwnd,True)


def game_windows():
    matches=[]
    @window_callback
    def inspect(hwnd, unused):
        if visible(hwnd):
            window=game_window(hwnd)
            if window and (minimized(hwnd) or (window[4]>=640 and window[5]>=360)):
                matches.append(window)
        return True
    enumerate_windows(inspect,0)
    return matches


def game_started():
    """Identify one running game without activating its window."""
    pids={window[1] for window in game_windows()}
    if len(pids)!=1:
        return None
    handle=open_proc(0x1000,False,pids.pop())
    if not handle:
        return None
    try:
        times=(ct.c_ulonglong*4)()
        read=bind(kernel,'GetProcessTimes',wt.BOOL,wt.HANDLE,*([ct.c_void_p]*4))
        if read(handle,*(ct.byref(times,8*i) for i in range(4))):
            return times[0]/10_000_000-11644473600
    finally:
        close(handle)


def focus_game():
    """On explicit launch, reuse the game's main window even when minimized."""
    matches=game_windows()
    if not matches:
        return False
    hwnd=max(matches,key=lambda w:w[4]*w[5])[0]
    if minimized(hwnd):
        show_window(hwnd,9)  # SW_RESTORE
    activate(hwnd)
    return True


def launch_game():
    """Use Steam directly even if Windows has no steam:// handler."""
    import winreg,subprocess,os
    if focus_game():
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as registry:
            steam=winreg.QueryValueEx(registry,'SteamExe')[0]
        subprocess.Popen([steam,'-applaunch','400750'],creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError:
        os.startfile('steam://rungameid/400750')
