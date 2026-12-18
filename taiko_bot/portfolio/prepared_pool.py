"""Share a single unassigned pool between background preparation and selection."""
from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import os

from . import policy
from .acceptance import digest
from .batch_storage import METADATA, _json, _pool


@contextmanager
def account_slot(path):
    """Standalone BatchStore callers have no center-wide calculation slot."""
    fd = os.open(path.with_suffix('.build.lock'), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def valid(expiry, now):
    return not expiry or datetime.fromisoformat(now) <= datetime.fromisoformat(expiry)


def matches(row, snapshot, version, key, now):
    if row is None or row['snapshot'] != snapshot:
        return False
    material = json.loads(row['material'])
    return (material.get('policyVersion', policy.LEGACY) == version and material.get('materialKey') == key
            and valid(material.get('evidenceValidUntil'), now))


def identity(snapshot, fingerprint, sequence, version, key):
    return digest([snapshot, fingerprint, sequence, version, key])


def read(db, token, now):
    row = db.execute('SELECT expiry, result FROM prepared_pool WHERE token=?', (token,)).fetchone()
    if row and valid(row['expiry'], now):
        return json.loads(row['result'])
    return None


def encode(result, version, now):
    """Validate and serialize before taking the SQLite writer or source lease."""
    if result.get('policyVersion', policy.LEGACY) != version:
        raise ValueError('prepared pool policy differs from selected policy')
    pool = _pool(result)
    expiry = policy.current_evidence(pool, now)[1] if version == policy.R3 else None
    payload = {name: result[name] for name in METADATA}
    payload.update(candidatePool=pool, policyVersion=version)
    if 'displayPolicy' in result:
        payload['displayPolicy'] = result['displayPolicy']
    return expiry, _json(payload)


def save(db, token, encoded):
    db.execute('INSERT INTO prepared_pool VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET '
               'token=excluded.token,expiry=excluded.expiry,result=excluded.result', (token, *encoded))
