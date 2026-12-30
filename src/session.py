"""Direct or relayed two-peer sessions. Peers also share a display name, portrait and faction."""
from app_version import VERSION
from peer_profile import local_profile, decode_profile, steam_id
import base64
import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import queue
import re
import secrets
import select
import time
import socket
import ssl
import struct
import tempfile
import threading
import zlib
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from conquest import Army, Save, PERSONAL, RESOURCES, SHARED, check, resource_keys

RELAY = ('transit.magic-wormhole.io',4001)
LIMIT = 128 * 1024**2


BASE62='0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
CODE_WIDTH={32:43,38:52}


def invitation(data,shared=False):
    value=int.from_bytes(data,'big')
    digits=[]
    for _ in range(CODE_WIDTH[len(data)]):
        value,index=divmod(value,62)
        digits.append(BASE62[index])
    return ('JC4' if shared else 'JC3')+''.join(reversed(digits))


def addresses():
    choices = list(dict.fromkeys(socket.gethostbyname_ex(socket.gethostname())[2]))
    return sorted((ip for ip in choices if not ip.startswith(('127.', '169.254.'))),
                  key=lambda ip: not ip.startswith(('192.168.', '10.'))) or ['127.0.0.1']


def roster(save, follow, *, rules=None):
    fields = (*PERSONAL,*resource_keys(rules),*SHARED,'name')
    return dict(kind='army',info={k:save.info[k] for k in fields if k in save.info},
                scene=save.army.text(),follow=follow)


def result(save):
    return dict(kind='result',info=save.info,scene=save.army.text(),
                maps={k:base64.b64encode(v).decode('ascii') for k,v in save.files.items()})


def campaign(save):
    return dict(result(save),kind='army',follow=None,snapshot=save.digest)


def unpack(msg):
    obj=Save.__new__(Save)
    obj.info=msg['info']
    check(all(isinstance(k,str) and isinstance(v,str) for k,v in obj.info.items()),'Invalid campaign fields')
    for key in ('army','enemyArmy', 'version','playedGames','name',*RESOURCES):
        check(key in obj.info, 'Missing campaign field '+key)
    obj.army=Army(msg['scene'])
    obj.files={}
    if msg['kind']=='result' or 'snapshot' in msg:
        check(obj.info['version']=='9' and all(k in obj.info for k in ('seed','mapPoints','gameVersion')),
              'Incomplete host conquest. Update both copies of Joint Command.')
        for k,v in msg['maps'].items():
            check(re.fullmatch(r'(?:point_\d+_\d+|hq_[ab])(?:\.grs)?',k),'Unexpected map record')
            obj.files[k]=base64.b64decode(v,validate=True)
    return obj


def certificate():
    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Joint Command')])
    now=dt.datetime.now(dt.timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name)
          .public_key(key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now-dt.timedelta(minutes=5)).not_valid_after(now+dt.timedelta(days=1))
          .sign(key, hashes.SHA256()))
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.TemporaryDirectory() as folder:
        pem=Path(folder)/'session.pem'
        pem.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption())+cert.public_bytes(serialization.Encoding.PEM))
        ctx.load_cert_chain(pem)
    return ctx,cert.fingerprint(hashes.SHA256())[:16]


def receive(sock,n):
    data=bytearray()
    while len(data)<n:
        chunk=sock.recv(min(n-len(data),65536))
        if not chunk:
            raise ConnectionError('Connection closed')
        data.extend(chunk)
    return bytes(data)


def frame(msg):
    raw=json.dumps(msg,separators=(',',':')).encode()
    check(len(raw)<=LIMIT,'Campaign too large for sync')
    data=zlib.compress(raw,3)
    check(len(data)<=LIMIT,'Campaign too large for sync')
    return memoryview(struct.pack('!I',len(data))+data)


def decode(data):
    dec=zlib.decompressobj()
    raw=dec.decompress(data,LIMIT)
    check(dec.eof,'Session data exceeds limit')
    msg=json.loads(raw)
    check(isinstance(msg,dict),'Invalid session data')
    return msg


class SessionQueue(queue.Queue):
    """Only replace adjacent live previews for the same campaign revision."""
    def put(self,item,block=True,timeout=None):
        if item.get('kind') in ('balances','board'):
            with self.mutex:
                if self.queue:
                    tail=self.queue[-1]
                    if tail.get('kind')==item['kind'] and tail.get('snapshot')==item.get('snapshot'):
                        self.queue[-1]=item
                        return
        super().put(item,block,timeout)


class Session:
    def __init__(self):
        self.events=SessionQueue(16)
        self.out=SessionQueue(8)
        self.done=threading.Event()
        self.peer=self.listener=self.transit=None
        self.route=self.identity=self.worker=None
        self.version=VERSION
        self.shared=False
        self._reset_peer()

    def _reset_peer(self):
        self.connected=False
        self.can_share=False
        self.peer_profile=self.peer_faction=None
        self.peer_steam_id=0

    def _post(self,msg):
        # The planner and confirmation dialogs may keep the UI busy. Apply
        # backpressure instead of dropping a transfer/receipt or disconnecting.
        while not self.done.is_set():
            try:
                self.events.put(msg,timeout=.25)
                return
            except queue.Full:
                continue

    def start(self,fn,*args):
        worker=threading.Thread(target=fn,args=args,daemon=True)
        worker.start()
        return worker

    def host(self,ip):
        self.shared=self.route is not None
        ctx,pin=certificate()
        token=secrets.token_bytes(16)
        s=self.listener=socket.socket()
        s.bind((ip,0))
        s.listen(4)
        s.settimeout(.5)
        data=socket.inet_aton(ip)+struct.pack('!H',s.getsockname()[1])+pin+token
        self.start(self.listen,ctx,token)
        return invitation(data,self.shared)

    def _serve(self,raw,ctx,token):
        # One listener authenticates each arrival in order. After routing,
        # only the assigned seat's worker owns the live TLS connection.
        sock=ctx.wrap_socket(raw,server_side=True)
        try:
            check(hmac.compare_digest(receive(sock,16),token),'Invalid invitation')
            if self.route is None:
                sock.sendall(b'OK')
                self.pump(sock)
                return
            routed=self.route(sock)
            if routed is None or self.done.is_set():
                return
            target,profile=routed
            target.worker=target.start(target._run_guest,sock,profile)
            sock=None
        finally:
            if sock is not None:
                sock.close()

    def _run_guest(self,sock,profile):
        with sock:
            try:
                self.pump(sock,profile)
            except Exception as exc:
                if not self.done.is_set():
                    self.lost(exc)

    def listen(self,ctx,token):
        while not self.done.is_set():
            try:
                raw,_=self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                with raw:
                    raw.settimeout(8)
                    self._serve(raw,ctx,token)
            except Exception as exc:
                if self.connected:
                    self.lost(exc)

    def internet(self):
        self.shared=self.route is not None
        ctx,pin=certificate()
        token=secrets.token_bytes(16)
        self.start(self.relay,ctx,pin,token)
        return invitation(pin+token,self.shared)

    def relay(self,server,pin,token):
        # A separate rendezvous label keeps the join credential off the relay.
        prefix=b'JointCommand/party/v1' if self.shared else b'JointCommand/relay/v1'
        label=hashlib.sha256(prefix+token).hexdigest()
        # The transit relay pairs opposite sides. All guests are on the
        # same side, even when they paste the code at the same time.
        side=('0000000000000001' if server else '0000000000000002') if self.shared else secrets.token_hex(8)
        deadline=time.monotonic()+35
        while not self.done.is_set():
            waiting_for_ally=False
            try:
                with socket.create_connection(RELAY,timeout=10) as raw:
                    self.transit=raw
                    raw.sendall(f'please relay {label} for side {side}\n'.encode('ascii'))
                    raw.settimeout(90 if server else 24)
                    waiting_for_ally=True
                    check(receive(raw,3)==b'ok\n','Relay did not pair the session')
                    waiting_for_ally=False
                    raw.settimeout(12)
                    if server:
                        self._serve(raw,server,token)
                        if self.shared:
                            continue
                    else:
                        self.authenticate(raw,pin,token)
            except Exception as exc:
                if (self.shared and not server and not self.connected and isinstance(exc,OSError)
                        and time.monotonic()<deadline and not self.done.wait(.25+secrets.randbelow(500)/1000)):
                    continue
                if not server or self.connected:
                    self.lost(exc)
                elif not (waiting_for_ally and isinstance(exc,(ConnectionError,socket.timeout))):
                    # An idle relay wait can end normally. A TCP connect timeout
                    # or refusal means the invitation itself cannot be reached.
                    self._post(dict(kind='relay_error',reason=str(exc)))
            finally:
                self.transit=None
            if not server or self.done.wait(2):
                return

    def join(self,code):
        self.shared=code.startswith('JC4')
        if self.shared or code.startswith('JC3'):
            width=len(code)-3
            size=next((n for n,w in CODE_WIDTH.items() if w==width),None)
            check(size and code.isascii() and code.isalnum(),'Invalid or incomplete invitation')
            value=0
            for char in code[3:]:
                value=value*62+BASE62.index(char)
            check(value.bit_length()<=size*8,'Invalid invitation')
            data=value.to_bytes(size,'big')
        elif code[:3].upper()=='JC2':
            payload=code[3:]
            check(re.fullmatch(r'[a-zA-Z2-7]{52}|[a-zA-Z2-7]{61}',payload),'Invalid or incomplete invitation')
            data=base64.b32decode(payload+'='*(-len(payload)%8),casefold=True)
            check(base64.b32encode(data).decode().rstrip('=')==payload.upper(),'Invalid invitation')
        else:
            relay=code.startswith('JC1-')
            check(relay or code.startswith('JC-'),'Paste the complete invitation from your host.')
            data=base64.urlsafe_b64decode(code[4 if relay else 3:]+'==')
            check(len(data)==(32 if relay else 38),'Incomplete invitation')
        if len(data)==32:
            self.start(self.relay,None,data[:16],data[16:])
            return
        check(len(data)==38,'Incomplete invitation')
        ip=ipaddress.ip_address(data[:4])
        check(not ip.is_multicast and not ip.is_unspecified,'Invalid host address')
        port,=struct.unpack('!H',data[4:6])
        self.start(self.connect,str(ip),port,data[6:22],data[22:])

    def connect(self,ip,port,pin,token):
        try:
            with socket.create_connection((ip,port),timeout=8) as raw:
                self.authenticate(raw,pin,token)
        except Exception as exc:
            self.lost(exc)

    def authenticate(self,raw,pin,token):
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname=False
        ctx.verify_mode=ssl.CERT_NONE
        with ctx.wrap_socket(raw) as sock:
            check(hmac.compare_digest(hashlib.sha256(sock.getpeercert(True)).digest()[:16],pin),
                  'Host identity does not match invitation')
            sock.sendall(token)
            if self.shared:
                check(self.identity is not None,'Choose your local profile before connecting.')
                campaign=receive(sock,32).hex()
                sock.sendall(bytes.fromhex(self.identity(campaign)))
            reply=receive(sock,2)
            check(reply!=b'IN','This profile is already connected to the lobby.')
            check(reply!=b'FL','This campaign is full. Returning players must use their original profile.')
            check(reply==b'OK','Invitation expired')
            self.pump(sock)

    def lost(self,exc):
        self._reset_peer()
        self._post(dict(kind='lost',reason=str(exc)))

    def announce_faction(self,army):
        if self.connected:
            self.out.put_nowait(dict(kind='faction',army=army))

    def handshake(self,sock):
        # The profile is the first frame on both old and new connections.
        # Check the release before opening a seat or queuing a campaign.
        try:
            profile=local_profile()
        except Exception:
            profile={}
        sock.sendall(frame(dict(profile,kind='profile',squad_share=1,version=self.version)))
        length,=struct.unpack('!I',receive(sock,4))
        check(0<length<=65536,'Invalid profile length')
        remote=decode(receive(sock,length))
        version=remote.get('version')
        if remote.get('kind')!='profile' or version!=self.version:
            if not isinstance(version,str) or not re.fullmatch(r'[0-9]{1,4}(?:\.[0-9]{1,4}){1,3}',version):
                version='older or unknown'
            reason=(f'Joint Command version mismatch (you {self.version}, peer {version}). '
                    'Install the latest version on every PC, then reconnect.')
            self._post(dict(kind='version_mismatch',reason=reason))
            return None
        return remote

    def pump(self,sock,profile=None):
        if profile is None:
            profile=self.handshake(sock)
            if profile is None:
                return
        # A host can accept a replacement peer before the UI has handled the
        # previous disconnect. Keep the old outbox isolated until it catches up.
        while not self.events.empty():
            if self.done.wait(.05):
                return
        if self.done.is_set():
            return
        self.peer=sock
        sock.setblocking(False)
        self.out=SessionQueue(8)
        self._reset_peer()
        self.peer_profile=decode_profile(profile)
        self.peer_steam_id=steam_id(profile.get('steam_id'))
        self.can_share=profile.get('squad_share')==1
        self.connected=True
        self._post(dict(kind='connected'))
        try:
            self._exchange(sock)
        finally:
            self.peer=None
            if self.done.is_set():
                self._reset_peer()

    def _exchange(self,sock):
        # One thread owns both directions of this TLS stream. Send bounded
        # chunks so two peers uploading large frames can still drain each other.
        outgoing=None
        incoming=bytearray()
        last_read=last_write=time.monotonic()
        while not self.done.is_set():
            now=time.monotonic()
            if now-last_read>45 or (outgoing and now-last_write>45):
                raise TimeoutError('Connection timed out')
            if not outgoing:
                try:
                    outgoing=frame(self.out.get_nowait())
                except queue.Empty:
                    if now-last_write>=5:
                        outgoing=frame({'kind':'ping'})
            buffered=sock.pending()
            readable,writable,_=select.select([sock],[sock] if outgoing else [],[],0 if buffered else .03)
            if writable:
                try:
                    count=sock.send(outgoing[:65536])
                except (ssl.SSLWantReadError,ssl.SSLWantWriteError,BlockingIOError):
                    pass
                else:
                    if not count:
                        raise ConnectionError('Connection closed')
                    outgoing=outgoing[count:] or None
                    last_write=time.monotonic()
            if readable or buffered:
                try:
                    data=sock.recv(65536)
                except (ssl.SSLWantReadError,ssl.SSLWantWriteError,BlockingIOError):
                    continue
                if not data:
                    raise ConnectionError('Connection closed')
                incoming.extend(data)
                while len(incoming)>=4:
                    length,=struct.unpack_from('!I',incoming)
                    check(0<length<=LIMIT,'Invalid message length')
                    if len(incoming)<length+4:
                        break
                    self._dispatch(decode(incoming[4:4+length]))
                    del incoming[:4+length]
                last_read=time.monotonic()

    def _dispatch(self,msg):
        if msg.get('kind')=='faction':
            army=msg.get('army')
            if isinstance(army,str) and re.fullmatch('[a-z0-9_-]{1,24}',army):
                self.peer_faction=army
        elif msg.get('kind') in ('army','result','ready','received','cancelled','synced','sync_error','editing',
                               'seat','seat_id','board','prepare','accepted','declined','share_squad','share_reply','balances'):
            self._post(msg)

    def close(self):
        self.done.set()
        self._reset_peer()
        transit,listener,peer=self.transit,self.listener,self.peer
        if transit:
            transit.close()
        if listener:
            listener.close()
        if peer:
            try:
                peer.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
