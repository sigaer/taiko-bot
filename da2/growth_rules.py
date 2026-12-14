"""Install an explicit immutable Makina rule set and verify every lookup."""
from hashlib import sha256
import json
from uuid import UUID

from .db import transaction
from .runtime import run_id, session

FILES = ('achievements.v1.json', 'collection.v1.json', 'continuous-rewards.v1.json',
         'preferences.v1.json', 'rules.v1.json')


def _digest(payload):
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return sha256(canonical.encode()).hexdigest()


def seed(conn, run, rules):
    if set(rules) != set(FILES) or any(not isinstance(raw, bytes) for raw in rules.values()):
        raise ValueError('complete Makina rule snapshot required')
    run = str(UUID(str(run)))
    with transaction(conn, 'growth', 'loader') as cur:
        for name in FILES:
            raw = rules[name].decode('utf-8')
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise ValueError('invalid Makina rule')
            digest = _digest(value)
            cur.execute('INSERT INTO growth.rule_config(run_id,name,digest,payload) '
                        'VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING', (run, name, digest, raw))
            cur.execute('SELECT digest,payload FROM growth.rule_config WHERE run_id=%s AND name=%s',
                        (run, name))
            if cur.fetchone() != (digest, value):
                raise ValueError('immutable Makina rule snapshot changed')


def rule(name):
    if name not in FILES:
        raise ValueError('unknown Makina rule name')
    with session('growth', readonly=True) as cur:
        cur.execute('SELECT digest,payload FROM growth.rule_config WHERE run_id=%s AND name=%s',
                    (run_id(), name))
        row = cur.fetchone()
        if not row or _digest(row[1]) != row[0]:
            raise ValueError('missing or invalid Makina rule snapshot')
        return row[1]
