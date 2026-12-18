"""Immutable official API inputs. Catalog promotion is separate from network I/O."""
from hashlib import sha256
import json


def encode(charts):
    if not isinstance(charts, list) or not 0 < len(charts) <= 50000:
        raise ValueError('invalid chart count')
    keys = [r.get("id") for r in charts]
    if not all(isinstance(k, str) and 0 < len(k) <= 256 for k in keys) or len(set(keys)) != len(keys):
        raise ValueError('missing or duplicate chart identity')
    body = json.dumps(sorted(charts, key=lambda c: c['id']), sort_keys=True,
                      ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return sha256(body.encode()).hexdigest(), body


def stage(cur, run, charts):
    digest, body = encode(charts)
    cur.execute("""INSERT INTO da2_catalog.ourtaiko_input(run_id,digest,charts)
        VALUES (%s,%s,%s::jsonb) ON CONFLICT (run_id,digest) DO NOTHING""", (run, digest, body))
    cur.execute("""SELECT jsonb_array_length(charts) FROM da2_catalog.ourtaiko_input
        WHERE run_id=%s AND digest=%s AND charts=%s::jsonb""", (run, digest, body))
    if cur.fetchone() != (len(charts),):
        raise ValueError('inconsistent API revision')
    return digest


def collect():
    # Network errors never create a partial revision. Do not start this from a read worker.
    from taiko_bot.offline.ourtaiko_catalog import fetch_charts
    from .runtime import run_id, session
    charts = fetch_charts()
    with session('catalog') as cur:
        return stage(cur, run_id(), charts)


def read(digest):
    from .runtime import run_id, session
    with session('catalog', readonly=True) as cur:
        cur.execute('SELECT charts FROM da2_catalog.ourtaiko_input WHERE run_id=%s AND digest=%s',
                    (run_id(), digest))
        row = cur.fetchone()
    if not row:
        raise LookupError('missing API revision')
    return row[0]
