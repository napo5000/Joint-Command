"""Local, single-GOH-instance bridge. No network or simulated controls."""
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
import mmap
import os
from pathlib import Path
import re
import secrets
import struct
import time
from slots import fingerprint

GAME_HASH='81a13de787c1869b766004cdcadb9ff99012f0b1b58b89db9a7741b10b9f059a'
MAGIC=0x31434a47
HEADER=struct.Struct('<IIiiIIQQQ')
REQUEST=struct.Struct('<QQ24s96s64sI5I16s256s')
EXTRA=struct.Struct('<5I256s4xQ')
EXTRA_OFFSET=856
CHANNEL_SIZE=4096+65536
MANUAL_LOAD=16
MANUAL_MAP=32
NAVIGATION=MANUAL_LOAD|MANUAL_MAP
RETURN_STATES=(4,5,8)  # Lobby, live battle, or finished
RETURN_WAIT_MS=90000
RETURN_MANUALLY='Automatic return failed. Go to the GOH main menu to finish syncing.'
assert HEADER.size==48 and 32+REQUEST.size==528

FAILURES={
    -1:'Unsupported GOH build. Load the save manually.',
    -2:'Joint Command declined the load request.',
    -3:'Return to the GOH main menu before loading.',
    -4:'The save changed. Check the prepared armies.',
    -5:'GOH did not find this save in its campaign list.',
    -6:'GOH reports incompatible mods or game version.',
    -7:'The game could not open this save.',
    -8:'Menu thread unavailable in this GOH session.',
    -9:'Ally changed or ambiguous. Check control in GOH.',
    -10:'The game session ended. Automatic transfers are off.',
    -11:'Check the current Conquest screen and continue in GOH.',
}

@dataclass(frozen=True)
class State:
    action:int
    status:int
    thread:int
    ui_thread:int
    heartbeat:int
    ticket:int
    detail:str

def ticks():
    fn=ct.windll.kernel32.GetTickCount64
    fn.restype=ct.c_ulonglong
    return fn()

def channel(pid):
    if os.name!='nt' or not pid:
        return None
    key=rf'Local\JointCommand.GOH.3.{int(pid)}'
    kernel=ct.windll.kernel32
    kernel.OpenFileMappingW.restype=wt.HANDLE
    handle=kernel.OpenFileMappingW(2,False,ct.c_wchar_p(key))
    if not handle:
        return None
    try:
        return mmap.mmap(-1,CHANNEL_SIZE,tagname=key,access=mmap.ACCESS_WRITE)
    finally:
        kernel.CloseHandle(wt.HANDLE(handle))

def read(view,pid):
    magic,owner,action,status,thread,ui,heartbeat,ticket,_=HEADER.unpack_from(view)
    if magic!=MAGIC or pid!=owner:
        return None
    return State(action,status,thread,ui,heartbeat,ticket,view[528:776].partition(b'\0')[0].decode('utf8','replace'))

def payload(path,digest,counts,flags,ticket,now,registration='',ally=''):
    profile=path.parent.parent.name
    name=path.stem
    mode=flags & ~NAVIGATION
    if (not re.fullmatch('[0-9]{1,20}',profile) or path.suffix.lower()!='.sav'
            or not re.fullmatch(r'[\x20-\x7e]{1,95}',name)
            or any(c in name for c in '/\\:*?"<>|') or name.endswith((' ','.'))
            or not re.fullmatch('[a-f0-9]{64}',digest) or len(counts)!=5
            or any(type(n)!=int or n<0 for n in counts) or sum(counts)>65535
            or (flags and mode not in (1,3,7,11,15))
            or (flags&2 and (not sum(counts) or not re.fullmatch('[a-f0-9]{12}',registration)))
            or (not flags&2 and (registration or any(counts)))):
        raise ValueError('Unsupported Conquest slot. Load it manually.')
    if mode in (3,11) and (not ally or '\0' in ally or len(ally.encode())>=256):
        raise ValueError('Cannot verify the ally’s Steam name. Reconnect the ally before starting.')
    return REQUEST.pack(ticket,now+5000,profile.encode(),name.encode(),digest.encode(),flags,*counts,
                        registration.encode(),ally.encode() if mode in (3,11) else b'')

def submit(view,pid,path,digest,counts=(0,)*5,flags=0,registration='',ally='',invitee=0,extras=()):
    state=read(view,pid)
    if not state or state.action or ticks()-state.heartbeat>3000:
        raise ValueError('Waiting for GOH to finish starting.')
    if state.status in (-1,-8):
        raise ValueError(FAILURES[state.status])
    if fingerprint(path)!=digest:
        raise ValueError(FAILURES[-4])
    ticket=secrets.randbits(63) or 1
    blob=payload(path,digest,counts,flags,ticket,ticks(),registration,ally)
    if len(extras) not in ((1,2) if flags&8 else (0,)):
        raise ValueError('Unexpected ally count for this battle.')
    more=struct.pack('<I4x',len(extras))+b''.join(
        EXTRA.pack(*waves,name.encode(),steam) for waves,name,steam in extras)
    # Only the game consumes action 1. Serialise local publishers so two
    # Joint Command windows can never interleave the request fields.
    kernel=ct.WinDLL('kernel32',use_last_error=True)
    kernel.CreateMutexW.restype=wt.HANDLE
    name=rf'Local\JointCommand.GOH.Writer.{int(pid)}'
    guard=kernel.CreateMutexW(None,False,ct.c_wchar_p(name))
    if not guard:
        raise ct.WinError(ct.get_last_error())
    try:
        if kernel.WaitForSingleObject(wt.HANDLE(guard),0) not in (0,128):
            raise ValueError('Another campaign load is pending.')
        try:
            current=read(view,pid)
            if not current or current.action or (current.ticket and struct.unpack_from('<Q',view,40)[0]>ticks()):
                raise ValueError('Another campaign load is pending.')
            view[32:528]=blob
            struct.pack_into('<IQ',view,844,os.getpid(),invitee if (flags & ~NAVIGATION) in (3,11) else 0)
            view[EXTRA_OFFSET:EXTRA_OFFSET+len(more)]=more
            view[12:16]=bytes(4)
            ct.c_long.from_buffer(view,8).value=1
        finally:
            kernel.ReleaseMutex(wt.HANDLE(guard))
    finally:
        kernel.CloseHandle(wt.HANDLE(guard))
    return ticket


class Launch:
    """One explicit host request, bound to the prepared slot, round and process."""
    def __init__(self,save,meta,round_id,sandbox=False,ally='',invitee=0,*,allies=None,
                 auto_load=True,auto_map=True,auto_invite=True):
        from joint_orders import registrations,intact
        self.path=save.path
        self.digest=save.digest
        self.next_battle=int(save.info['playedGames'])+1
        self.round_id=round_id
        self.ally=ally
        self.invitee=0
        self.warning=''
        self.returning=False
        self.return_deadline=0
        self.return_digest=b''
        self.registration=meta.get('native','')
        self.flags=1
        self.counts=(0,)*5
        self.extras=[]
        if self.registration:
            if not intact(save.army,meta['roster'],self.registration):
                raise ValueError('Ally registrations no longer match the prepared army.')
            _,self.counts=registrations(meta['roster'],self.registration)
            self.flags=7 if sandbox else 3
            n=meta.get('commanders',2)-1
            seats=([('',0)]*n if sandbox else list(allies) if allies is not None else [(ally,invitee)])
            if n not in (1,2,3) or len(seats)!=n or {r[3] for r in meta['roster'] if r[3]}!=set(range(1,n+1)):
                raise ValueError('Reconnect all prepared commanders before starting.')
            names=[name for name,_ in seats]
            ids=[steam for _,steam in seats if steam]
            if not sandbox and (any(not name.strip() or '\0' in name or len(name.encode())>=256 for name in names)
                    or len(set(names))!=n or len(set(ids))!=len(ids)):
                self.warning='Cannot uniquely identify allies. Invite and transfer manually in GOH.'
                self.flags=1
                self.registration=''
                self.counts=(0,)*5
            else:
                # The DLL skips invitation listeners for zero Steam IDs.
                # Keep the validated seat names and markers for squad control.
                if not auto_invite:
                    seats=[(name,0) for name,_ in seats]
                self.ally,self.invitee=seats[0]
                if n>1:
                    self.flags|=8
                    self.extras=[(registrations(meta['roster'],self.registration,i)[1],name,steam)
                                 for i,(name,steam) in enumerate(seats[1:],2)]
        self.auto_load=auto_load
        self.auto_map=auto_map
        if not auto_load:
            self.flags|=MANUAL_LOAD
        if not auto_map:
            self.flags|=MANUAL_MAP
        self.deadline=time.monotonic()+180
        self.next_check=0
        self.pid=self.ticket=self.last=self.view=None
        self.checkpoint=None
        self.done=False

    def observations(self):
        if not self.ticket or not self.view or (self.flags & ~NAVIGATION) not in (3,11):
            return b''
        version=struct.unpack_from('<I',self.view,840)[0]
        state=read(self.view,self.pid)
        if version%2 or not state or state.ticket!=self.ticket:
            return b''
        data=self.view[4096:CHANNEL_SIZE]
        return data if version==struct.unpack_from('<I',self.view,840)[0] else b''

    def finish(self,save):
        if self.returning or self.done or not self.ticket or self.path!=save.path:
            return False
        if save.digest==self.digest or int(save.info['playedGames'])!=self.next_battle:
            return False
        state=read(self.view,self.pid)
        if not state or state.ticket!=self.ticket or state.action or state.status not in RETURN_STATES:
            return False
        if fingerprint(self.path)!=save.digest:
            raise ValueError('GOH is still saving. Waiting for the final result.')
        now=ticks()
        self.return_deadline=now+RETURN_WAIT_MS
        self.return_digest=save.digest.encode('ascii')
        self.view[776:840]=self.return_digest
        ct.c_uint64.from_buffer(self.view,40).value=now+5000
        ct.c_long.from_buffer(self.view,8).value=3
        self.returning=True
        return True

    def close(self):
        self.done=True
        if self.view is not None:
            state=read(self.view,self.pid)
            if self.ticket and state and state.ticket==self.ticket:
                ct.c_uint64.from_buffer(self.view,40).value=0
            self.view.close()
            self.view=None

    def update(self,windows,read_game):
        now=time.monotonic()
        if self.done or now<self.next_check:
            return None
        self.next_check=now+.25
        pids={window[1] for window in windows()}
        if len(pids)>1:
            raise ValueError('More than one GOH instance is open.')
        if self.pid and self.pid not in pids:
            raise ValueError('GOH closed. Automatic transfers are off.')
        if not self.ticket:
            if now>self.deadline:
                raise ValueError('GOH did not reach the main menu. Try Open GOH again.')
            if not pids:
                return None
            current=read_game()
            if not current.menu:
                return None
            if not current.session or current.session[2]!=self.path.parent.parent.name:
                raise ValueError('Open GOH on the campaign’s profile and try again.')
            self.pid=next(iter(pids))
            if self.view is None:
                self.view=channel(self.pid)
            if self.view is None:
                raise ValueError('Restart GOH with the Joint Command runtime installed.')
            state=read(self.view,self.pid)
            if state and state.status in (-1,-8):
                raise ValueError(FAILURES[state.status])
            if not state or ticks()-state.heartbeat>3000:
                return None
            self.checkpoint=current
            self.ticket=submit(self.view,self.pid,self.path,self.digest,self.counts,self.flags,self.registration,self.ally,self.invitee,self.extras)
            return None
        state=read(self.view,self.pid)
        tick=ticks()
        if not state or state.ticket!=self.ticket or tick-state.heartbeat>120000:
            if self.returning:
                raise ValueError(RETURN_MANUALLY)
            raise ValueError('GOH stopped responding to Joint Command.')
        if state.action:
            # GOH only consumes the return on a rendered frame. Keep it leased
            # while the game is minimized or transitioning out of the battle.
            # Never extend an initial load, a cancelled return or a DLL-owned action.
            if self.returning and state.action==3:
                lease=struct.unpack_from('<Q',self.view,40)[0]
                if (tick>=self.return_deadline or not tick<=lease<=tick+10000
                        or state.status not in RETURN_STATES or self.view[776:840]!=self.return_digest):
                    raise ValueError(RETURN_MANUALLY)
                ct.c_uint64.from_buffer(self.view,40).value=min(tick+5000,self.return_deadline)
            return None
        if state.status<0:
            if self.returning:
                raise ValueError(RETURN_MANUALLY)
            raise ValueError(FAILURES.get(state.status,'Check the current screen in GOH.'))
        ct.c_uint64.from_buffer(self.view,40).value=tick+5000
        change=state.status,state.detail
        if self.last==change:
            return None
        self.last=change
        if state.status in (7,10):
            self.close()
        return change


class Session:
    """Clearing a lobby also withdraws any live game request."""
    def __init__(self):
        self.active=None
        self.warning=''
        self.message=''
        self.message_until=0

    def clear(self):
        if self.active:
            self.active.close()
        self.active=None
        self.warning=self.message=''
        self.message_until=0

    def stop(self,reason):
        self.clear()
        self.warning=reason
