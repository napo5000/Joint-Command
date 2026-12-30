"""Provision the bundled runtime and the local mission companion."""
from pathlib import Path
import os
import subprocess
from zipfile import BadZipFile
from joint_orders import ensure_installed

import tempfile
from slots import fingerprint
from native_bridge import GAME_HASH
from native_release import RUNTIME_HASH
from app_paths import ROOT

PARTY_PREVIEW='a0e06d8d47f0cb6524c3716e969e583c3fefa6231e50c2861fc4599192f4f10e'
PREVIOUS_RUNTIME='7157f9e127b46a63f2f4c11d339aaeb1b04c8ff057e2fae4fbf4e6cee2504e0b'
LEGACY_RUNTIME='afc7ee2433831915c0ce96d38d1a3ce9a3a53b4d49b3660ba93e0df307fcb456'
PACKAGE=ROOT/'Runtime'


def directory(root):
    return Path(root)/'binaries'/'x64'


def available(root):
    folder=directory(root)
    dll=folder/'dxgi.dll'
    try:
        return (dll.is_file() and not dll.is_symlink() and fingerprint(dll)==RUNTIME_HASH
                and fingerprint(folder/'call_to_arms.exe')==GAME_HASH)
    except OSError:
        return False


def configure(root,package,remove=False):
    folder=directory(root)
    target=folder/'dxgi.dll'
    previous=fingerprint(target) if target.is_file() and not target.is_symlink() else None
    upgrade=previous in (PARTY_PREVIEW,PREVIOUS_RUNTIME,LEGACY_RUNTIME)
    if target.is_symlink() or (target.exists() and not upgrade and fingerprint(target)!=RUNTIME_HASH):
        raise ValueError('Another DXGI or ReShade installation is present. No files changed.')
    if remove:
        if target.exists():
            target.unlink()
        return 'Joint Command host runtime removed. Restart Joint Command to use manual loading.'
    if fingerprint(folder/'call_to_arms.exe')!=GAME_HASH:
        raise ValueError('This GOH build is unsupported. No files changed.')
    if target.exists() and not upgrade:
        return 'Joint Command host runtime already installed.'
    if any((folder/name).exists() for name in ('d3d11.dll','ReShade.ini','ReShade64.dll')):
        raise ValueError('A graphics add-on is present. No files changed.')
    source=Path(package)/'JointCommandRuntime.dll'
    if fingerprint(source)!=RUNTIME_HASH:
        raise ValueError('The host runtime does not match this build of Joint Command.')
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staged=Path(tmp)/'JointCommandRuntime.dll'
        staged.write_bytes(source.read_bytes())
        if fingerprint(staged)!=RUNTIME_HASH:
            raise ValueError('Could not verify the host runtime.')
        if upgrade:
            if target.is_symlink() or fingerprint(target)!=previous:
                raise ValueError('The graphics library changed during setup.')
            os.replace(staged,target)
        else:
            os.link(staged,target)
    return 'Host runtime installed. Restart Joint Command and prepare a new battle.'


def running():
    processes=subprocess.check_output(
        ['tasklist','/FI','IMAGENAME eq call_to_arms.exe','/NH'],
        creationflags=subprocess.CREATE_NO_WINDOW,timeout=5)
    return b'call_to_arms.exe' in processes.lower()


def provision(root,out):
    """Return a short setup notice and whether to retry when GOH exits."""
    messages=[]
    try:
        notice=ensure_installed(root)
        if notice:
            messages.append('Companion mod installed.' if notice.startswith('JointCommand installed.') else notice)
    except (OSError,ValueError,BadZipFile,KeyError) as exc:
        messages.append(f'Companion mod unavailable. {exc}')
    try:
        if not (out/'runtime-disabled').exists() and not available(root):
            if running():
                messages.append('Close GOH once to finish setup automatically.')
                return ' '.join(messages),True
            configure(root,PACKAGE)
            messages.append('Host runtime installed.')
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        messages.append(f'Automatic loading unavailable. {exc}')
    return ' '.join(messages),False


def setup(root,out,remove=False):
    from tkinter import messagebox
    try:
        if running():
            raise ValueError('Close GOH before changing the host runtime.')
        out.mkdir(parents=True,exist_ok=True)
        result=configure(root,PACKAGE,remove)
        disabled=out/'runtime-disabled'
        if remove:
            disabled.touch()
        else:
            disabled.unlink(missing_ok=True)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        messagebox.showerror('Joint Command',str(exc))
        return 1
    messagebox.showinfo('Joint Command',result)
    return 0
