"""Persistent campaign callsigns, shared by all profiles on this PC."""
from contextlib import closing
from pathlib import Path
import random
import sqlite3

WORDS = Path(__file__).with_suffix('.txt').read_text(encoding='ascii').split()


def draw(home, out):
    out.mkdir(parents=True, exist_ok=True)
    # Serialize suggestions even when two launchers open New Campaign together.
    with closing(sqlite3.connect(out/'campaign_names.sqlite3')) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS draws (word TEXT PRIMARY KEY, count INTEGER)')
        counts = dict(db.execute('SELECT word, count FROM draws'))
        taken = {p.stem.upper() for folder, pattern in (
            (out/'Campaigns', '*/jc-*.sav'),
            (home/'profiles', '*/campaign/jc-*.sav'),
        ) for p in folder.glob(pattern, case_sensitive=False)}
        # Use the lowest available round, including saves from before this feature.
        pool = []
        lowest = None
        for word in WORDS:
            number = counts.get(word, 0) + 1
            base = 'JC-' + word
            while (name := base if number == 1 else base + str(number)) in taken:
                number += 1
            if lowest is None or number < lowest:
                lowest = number
                pool.clear()
            if number == lowest:
                pool.append((word, name))
        word, name = random.choice(pool)
        db.execute('INSERT OR REPLACE INTO draws VALUES (?, ?)', (word, lowest))
        return name
