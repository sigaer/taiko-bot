"""Run-scoped command switches and deduplication. No client-side authority cache."""
from collections import defaultdict
from contextlib import contextmanager
from hashlib import sha256

from .runtime import run_id, session


def hashed(text):
    return sha256(text.encode()).hexdigest()


@contextmanager
def active(*, readonly=False):
    with session('control', readonly=readonly) as cur:
        cur.execute('SELECT 1 FROM control.switch_source WHERE run_id=%s', (run_id(),))
        if not cur.fetchone():
            raise ValueError('inactive command configuration')
        yield cur


def ready():
    with active(readonly=True):
        return


def whitelist():
    result = defaultdict(set)
    with active(readonly=True) as cur:
        cur.execute('SELECT bot_id,group_id FROM control.group_allow WHERE run_id=%s', (run_id(),))
        for bot, group in cur:
            result[bot].add(group)
    return {bot: frozenset(groups) for bot, groups in result.items()}


def flags(group):
    if not group:
        return {}
    with active(readonly=True) as cur:
        cur.execute('SELECT feature,enabled FROM control.feature_switch WHERE run_id=%s AND group_id=%s',
                    (run_id(), group))
        return dict(cur)


def apply(group, name, enabled):
    with active() as cur:
        cur.execute("""INSERT INTO control.feature_switch(run_id,group_id,feature,enabled,updated_at)
                       VALUES(%s,%s,%s,%s,floor(extract(epoch FROM clock_timestamp())))
                       ON CONFLICT(run_id,group_id,feature) DO UPDATE SET
                           enabled=excluded.enabled,updated_at=excluded.updated_at
                       WHERE feature_switch.enabled IS DISTINCT FROM excluded.enabled""",
                    (run_id(), group, name, enabled))
        return cur.rowcount == 1


def claim(kind, key):
    # The unique key arbitrates concurrent dispatch. Expiry and replacement are
    # one statement. Old snapshot evidence is never deleted by the application.
    with active() as cur:
        cur.execute("""INSERT INTO control.message_claim(run_id,kind,key_hash,created)
                       VALUES(%s,%s,%s,extract(epoch FROM clock_timestamp()))
                       ON CONFLICT(run_id,kind,key_hash) DO UPDATE SET created=excluded.created
                       WHERE message_claim.created < excluded.created - 172800""",
                    (run_id(), kind, hashed(key)))
        return cur.rowcount == 1
