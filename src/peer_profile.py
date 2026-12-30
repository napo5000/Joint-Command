"""Steam lobby identity and fixed-size RGB portraits."""
import base64
import re
import unicodedata
from PIL import Image, ImageOps
from pathlib import Path

SIZE = 96
PIXELS = SIZE * SIZE * 3


def steam_account():
    """Resolve the active Steam persona and avatar path, even without cached artwork."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as k:
            home=Path(winreg.QueryValueEx(k,'SteamPath')[0])
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam\ActiveProcess') as k:
            uid=winreg.QueryValueEx(k,'ActiveUser')[0]
        wanted=str(76561197960265728+uid)
        current=False
        with (home/'config/loginusers.vdf').open(encoding='utf-8-sig') as stream:
            for line in stream:
                fields=re.findall(r'"([^"]*)"',line)
                if len(fields)==1:
                    current=fields[0]==wanted
                if current and len(fields)==2 and fields[0]=='PersonaName':
                    return fields[1][:64], home/'config'/'avatarcache'/(wanted+'.png')
    except (OSError,UnicodeError):
        pass
    return '',None


def persona():
    return steam_account()[0]


def display_name(value):
    if not isinstance(value,str):
        return ''
    return ' '.join(''.join(c for c in value[:64] if unicodedata.category(c)[0]!='C').split())


def steam_id(value):
    # Public universe, individual desktop account (SteamID64).
    if isinstance(value,str) and re.fullmatch('[0-9]{17}',value):
        account=int(value)
        if 76561197960265728 < account <= 76561197960265728+0xffffffff:
            return account
    return 0


def local_profile():
    name,path=steam_account()
    avatar=''
    if path:
        try:
            with Image.open(path,formats=['PNG']) as source:
                if max(source.size)<=1024:
                    image=ImageOps.fit(source.convert('RGB'),(SIZE,SIZE),Image.Resampling.LANCZOS)
                    avatar=base64.b64encode(image.tobytes()).decode('ascii')
        except (OSError,ValueError,Image.DecompressionBombError):
            pass
    profile=dict(kind='profile',name=display_name(name),avatar=avatar)
    if path and name and steam_id(path.stem):
        profile['steam_id']=path.stem
    return profile


def decode_profile(msg):
    name=display_name(msg.get('name'))
    value=msg.get('avatar')
    if isinstance(value,str) and len(value)==PIXELS*4//3:
        try:
            raw=base64.b64decode(value,validate=True)
            if len(raw)==PIXELS:
                return name,raw
        except ValueError:
            pass
    return name,None
