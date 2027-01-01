"""Translate GoH activation order to Joint Command's highest-priority-first order."""
from pathlib import PureWindowsPath
import re


_ENTRY = re.compile(r'"([^"{}\\/:<>|?*\x00-\x1f]+)(?::\d+)?"')


def entries(raw):
    """Read one complete stack. A missing layer must never quietly become vanilla."""
    raw = raw or ''
    names = []
    end = 0
    for match in _ENTRY.finditer(raw):
        name = match[1]
        if (raw[end:match.start()].strip() or name.strip() != name or name.endswith('.')
                or PureWindowsPath(name).is_reserved()):
            raise ValueError('Invalid mod name or load order.')
        names.append(name)
        end = match.end()
    if raw[end:].strip():
        raise ValueError('Cannot read the active mod list. Check your GoH profile.')
    return names


def save_stack(active):
    # Our campaigns and catalogs store the last mounted layer first. GoH
    # can write activation order instead when it creates the co-op lobby.
    return '\r\n\t\t'.join(f'"{name}:0"' for name in reversed(entries(active))) or None


def identity(raw, *, ignore_capacity=False):
    """Timestamps, indentation and case can change on resave. Priority cannot."""
    return tuple(name.casefold() for name in entries(raw)
                 if not ignore_capacity or name.casefold() != 'jointcommandcapacity')


def matches(a, b):
    return a == b or identity(a) == identity(b)


def layer_dirs(root, raw):
    workshop = root.parents[1]/'workshop/content/400750'
    mounted=set()
    for name in reversed(entries(raw)):
        match = re.fullmatch(r'mod_(\d+)',name,re.I)
        folder = workshop/match[1] if match else root/'mods'/name
        if name.lower()=='jointcommandconquest':
            # Rebuild from the source layers even when GoH retained the
            # battle companion in its active list after the last match.
            from conversion import _verified
            _verified(folder)
            continue
        translations=(folder/'mod.info').is_file() and (folder/'localizations').is_dir()
        if not (folder/'resource').is_dir() and not translations:
            raise ValueError(f'Missing mod {name}. Install the same mods as the host in GoH.')
        if ((folder/'start_hearts_of_conquest.pyw').is_file() and (folder/'app').is_dir()):
            raise ValueError('Hearts of Conquest uses a separate campaign manager. Disable it in GoH before using Joint Command.')
        info=folder/'mod.info'
        mounted_name=name
        if info.is_file():
            # Quoted descriptions and commented examples are not requirements.
            data=info.read_text('utf-8-sig',errors='replace')
            data=re.sub(r'("(?:[^"\\]|\\.)*")|;[^\r\n]*',lambda m:m[1] or '',data)
            label=re.search(r'\{\s*name\s+"([^"]+)"\s*\}',data,re.I)
            if label:
                mounted_name=label[1]
            for dep in re.findall(r'\{\s*require\s+"([^"]+)"\s*\}',data,re.I):
                dep=re.sub(r':\d+$','',dep.strip())
                if dep and dep.casefold() not in mounted:
                    raise ValueError(f'Enable {dep} before {mounted_name} in GoH, then apply the mod order.')
        mounted.update((name.casefold(),mounted_name.casefold()))
        yield folder/'resource'
