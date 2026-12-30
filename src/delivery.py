"""Replay-safe delivery of a battle result to one local client slot."""
import hashlib
import json

from conquest import check
from slots import atomic_json, fingerprint, replace


def result_id(save):
    # Installing a result preserves the local name and updates the timestamp.
    # Everything else must match, including the strategic map and inventories.
    content = {
        'info': {k: v for k, v in save.info.items() if k not in ('name', 'timestamp')},
        'scene': save.army.text(),
        'maps': {k: hashlib.sha256(v).hexdigest() for k, v in save.files.items()},
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def receipt_path(local, out):
    slot = hashlib.sha256(str(local.path.resolve()).casefold().encode()).hexdigest()
    return out / 'Client receipts' / (slot + '.json')


def already_saved(local, out, battle, expected):
    if not local or not battle or not expected or fingerprint(local.path) != local.digest:
        return False
    path = receipt_path(local, out)
    if path.exists():
        receipt = json.loads(path.read_text(encoding='utf8'))
        if (receipt['battle'] == battle and receipt['result'] == expected
                and receipt['after'] == local.digest):
            return True
    # Also recover a result saved by an older build without a receipt.
    return result_id(local) == expected


def save_result(local, saved, out, battle, expected):
    check(expected == result_id(saved), 'The battle result changed. Reconnect to the host.')
    def journal(new_digest):
        # If installation fails this record cannot acknowledge the old file.
        atomic_json(receipt_path(local, out),
                    dict(battle=battle, result=expected, after=new_digest))
    return replace(local, saved, out / 'Client backups', before_commit=journal)
