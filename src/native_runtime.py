"""Provision the bundled runtime and the local mission companion."""
from pathlib import Path
import os
import subprocess
from zipfile import BadZipFile
import joint_orders
from joint_orders import ensure_installed

import tempfile
from slots import fingerprint
from native_bridge import GAME_HASH
from native_release import RUNTIME_HASH
from app_paths import ROOT

RELEASE_010='2441e8f3fe73f871c8cdf5f1c83062d38c6f8e579ddfd7b9f5d803042494154b'
INFO_010='3f2f204a9182cbabc4720e40f8b79eb5575390a9b4e36645825c4fa034e00526'
PARTY_PREVIEW='a0e06d8d47f0cb6524c3716e969e583c3fefa6231e50c2861fc4599192f4f10e'
RELEASE_117='4127e725184051d371ef667543ddd48a781ae52b196f26fc345fdff6694e3c92'
PREVIOUS_RUNTIME='7157f9e127b46a63f2f4c11d339aaeb1b04c8ff057e2fae4fbf4e6cee2504e0b'
LEGACY_RUNTIME='afc7ee2433831915c0ce96d38d1a3ce9a3a53b4d49b3660ba93e0df307fcb456'
PACKAGE=ROOT/'Runtime'


def directory(root):
    return Path(root)/'binaries'/'x64'


def disabled(out):
    """Settings uninstall disables both components across restarts."""
    return (out/'integration-disabled').exists()


def _linked(path):
    return path.is_symlink() or path.is_junction()


def _ours(digest):
    return digest in (RUNTIME_HASH,RELEASE_117,RELEASE_010,PARTY_PREVIEW,PREVIOUS_RUNTIME,LEGACY_RUNTIME)


def _linked_runtime(dll):
    return any(_linked(p) for p in (dll.parent.parent,dll.parent,dll))


def available(root):
    folder=directory(root)
    dll=folder/'dxgi.dll'
    try:
        return (not _linked_runtime(dll) and dll.is_file() and fingerprint(dll)==RUNTIME_HASH
                and fingerprint(folder/'call_to_arms.exe')==GAME_HASH)
    except OSError:
        return False


def configure(root,package,remove=False):
    folder=directory(root)
    target=folder/'dxgi.dll'
    if _linked_runtime(target):
        raise ValueError('Another DXGI path is linked. No files changed.')
    previous=fingerprint(target) if target.is_file() else None
    upgrade=_ours(previous) and previous!=RUNTIME_HASH
    if target.exists() and not _ours(previous):
        raise ValueError('Another DXGI or ReShade installation is present. No files changed.')
    if remove:
        if previous:
            if _linked_runtime(target) or fingerprint(target)!=previous:
                raise ValueError('The graphics library changed during removal.')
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
            if _linked_runtime(target) or fingerprint(target)!=previous:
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


def _remove_companion(root):
    """Remove only the exact three-file local package generated from stock GOH."""
    mods=root/'mods'
    local=mods/joint_orders.NAME
    mission=local/'resource'/joint_orders.SCRIPT
    triggers=mission.with_name('joint_command.inc')
    info=local/'mod.info'
    keep='Kept an unverified local companion.'
    if _linked(mods) or _linked(local):
        return keep
    if not local.exists():
        return ''
    # Check each directory before descending. Never recurse into extra content,
    # custom missions, junctions or the player's Steam Workshop subscriptions.
    directories=(local,local/'resource',local/'resource/map',mission.parent)
    files=(info,mission,triggers)
    for folder in directories:
        expected={p for p in (*directories,*files) if p.parent==folder}
        if not folder.is_dir() or _linked(folder) or set(folder.iterdir())!=expected:
            return keep
    if any(_linked(p) or not p.is_file() for p in files):
        return keep
    try:
        stock=joint_orders.script(root,None)
    except (OSError,ValueError,BadZipFile,KeyError):
        return keep
    if info.read_bytes()!=joint_orders.INFO and fingerprint(info)!=INFO_010:
        return keep
    if mission.read_bytes()!=stock or triggers.read_bytes()!=joint_orders.triggers():
        return keep
    for path in files:
        path.unlink()
    for folder in reversed(directories):
        folder.rmdir()
    return ''


def uninstall(root,out):
    """Opt out before removal so a pending startup retry cannot reinstall."""
    if running():
        raise ValueError('Close GOH before uninstalling.')
    out.mkdir(parents=True,exist_ok=True)
    marker=out/'integration-disabled'
    already_disabled=disabled(out)
    if not already_disabled:
        marker.touch(exist_ok=False)
    dll=directory(root)/'dxgi.dll'
    notes=[]
    try:
        if _linked_runtime(dll) or (dll.exists() and (not dll.is_file() or not _ours(fingerprint(dll)))):
            notes.append('Kept another graphics add-on.')
        else:
            configure(root,PACKAGE,remove=True)
    except (OSError,ValueError):
        # If removal was blocked, keep the Settings action available for retry.
        if not already_disabled:
            marker.unlink(missing_ok=True)
        raise
    try:
        notes.append(_remove_companion(root))
    except OSError as exc:
        notes.append(f'Could not remove the local companion. {exc}')
    try:
        from conversion import remove
        remove(root)
    except (OSError,ValueError) as exc:
        notes.append(f'Kept the conversion package. {exc}')
    return ' '.join(filter(None,['Game integration uninstalled.',*notes]))


def reinstall(root,out):
    if running():
        raise ValueError('Close GOH before reinstalling.')
    out.mkdir(parents=True,exist_ok=True)
    configure(root,PACKAGE)
    (out/'runtime-disabled').unlink(missing_ok=True)
    (out/'integration-disabled').unlink(missing_ok=True)
    notice,_=provision(root,out)
    return ' '.join(filter(None,['Game integration installed.',notice]))


def provision(root,out):
    """Return a short setup notice and whether to retry when GOH exits."""
    if disabled(out):
        return '',False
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
        result=reinstall(root,out) if not remove and disabled(out) else configure(root,PACKAGE,remove)
        marker=out/'runtime-disabled'
        if remove:
            marker.touch()
        else:
            marker.unlink(missing_ok=True)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        messagebox.showerror('Joint Command',str(exc))
        return 1
    messagebox.showinfo('Joint Command',result)
    return 0
