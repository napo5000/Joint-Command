"""Resolve the current Gates of Hell campaign without relying on save timestamps."""
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GameState:
    menu: bool = False
    candidate: tuple[str, Path] | None = None
    end: int = 0
    load: int = -1
    session: tuple = ()

    def loaded_after(self, earlier, path):
        return (self.session == earlier.session and self.load >= earlier.end
                and self.candidate is not None and self.candidate[1] == path)


def game_state(home, started):
    if started is None:
        return GameState()
    log = home / 'log' / 'game.log'
    stat = log.stat()
    if stat.st_mtime < started:
        return GameState()
    profile = name = None
    menu = False
    load = -1
    with log.open('rb') as stream:
        for raw in stream:
            if not raw.endswith(b'\n'):
                continue
            line = raw.partition(b'] ')[2].rstrip(b'\r\n')
            if line.startswith(b'GUI: Activate page '):
                menu = line == b'GUI: Activate page page_main'
                if menu:
                    name = None
            if line.startswith((b'GUI: Close active normal page page_main',
                                b'GUI: Close inactive normal page page_main')):
                menu = False
            match = re.fullmatch(rb'Loading profile ([0-9]+) from file .*', line)
            if match:
                menu = False
                profile = match[1].decode('ascii')
                name = None
            elif line.startswith((b'Creating Campaign:', b'Loading Campaign:')):
                menu = False
                load = stream.tell()-len(raw) if line.startswith(b'Loading') else -1
                name = line.split(b':', 1)[1].strip().decode('utf8').strip('"')
            elif line.startswith((b'GUI: Close active normal page page_dynamic_campaign',
                                  b'GUI: Close inactive normal page page_dynamic_campaign',
                                  b'Campaign file is corrupted!', b'No campaign name provided!')):
                name = None
        return GameState(menu, _candidate(home, profile, name), stream.tell(),
                         load, (started, stat.st_ino, profile))


def _candidate(home, profile, name):
    if not profile or not name:
        return None
    if name.lower().endswith('.sav'):
        name = name[:-4]
    if (not name or name.casefold().startswith(('client ', 'joint ')) or
            any(c in name for c in '/\\:*?"<>|\0') or name in ('.', '..')):
        return None
    folder = home / 'profiles' / profile / 'campaign'
    path = folder / (name.lower() + '.sav')
    if not path.is_symlink() and path.resolve().parent == folder.resolve():
        return name, path


def campaign_candidate(home, started):
    """Return the open campaign's name and expected path, even before first save."""
    return game_state(home, started).candidate


def campaign_path(home, started):
    candidate = campaign_candidate(home, started)
    if candidate and candidate[1].is_file():
        return candidate[1]
