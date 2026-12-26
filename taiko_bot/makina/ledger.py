"""Makina persistence. Only this connection can write the growth projection."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import stat
from threading import Lock

from .schema import migrate
from taiko_bot.runtime.request_timing import count, phase, trace_sqlite


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def publication(grant):
    return dict(id=grant.publication_id, sequence=grant.sequence, fingerprint=grant.fingerprint,
                source=grant.source, lineage=grant.lineage, catalog=grant.catalog_revision)


_CREATE_LOCK = Lock()


class PublicationConflict(ValueError):
    """The native head is inconsistent with a previously observed receipt."""


def observe_player(conn, grant, now):
    current = publication(grant)
    player = grant.player_id
    row = conn.execute('SELECT last_publication FROM player WHERE player=?', (player,)).fetchone()
    if row is None:
        frozen = encode(current)
        conn.execute('INSERT INTO player VALUES(?,?,?,?)', (player, now, frozen, frozen))
        conn.execute('INSERT INTO profile(player) VALUES(?)', (player,))
        return
    prior = json.loads(row[0])
    seq = current['sequence']
    if seq == prior['sequence']:
        conflict = (current['id'] != prior['id'] or
                    (current['catalog'] == prior['catalog'] and current['fingerprint'] != prior['fingerprint']))
    else:
        conflict = (seq < prior['sequence'] or current['id'] == prior['id'] or
                    (seq == prior['sequence'] + 1 and grant.previous_publication_id != prior['id']))
    if conflict:
        raise PublicationConflict('当前成绩版本与上次读取的 Publication 冲突')
    if row[0] != encode(current):
        conn.execute('UPDATE player SET last_publication=? WHERE player=?', (encode(current), player))


class Ledger:
    def __init__(self, path):
        self.path = Path(path)

    def _prepare(self):
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if self.path.parent.is_symlink():
            raise ValueError('Makina 数据目录不能是符号链接')
        # Never open then close another fd for an existing SQLite file. On Unix
        # that could release process-wide SQLite locks held by another thread.
        with _CREATE_LOCK:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
            info = self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('无效的 Makina 数据库路径')

    @staticmethod
    def _ready(conn, *, visits=False):
        from .schema import APPLICATION_ID, VERSION
        return (conn.execute('PRAGMA application_id').fetchone()[0] == APPLICATION_ID
                and conn.execute('PRAGMA user_version').fetchone()[0] == VERSION
                and conn.execute("SELECT 1 FROM sqlite_master WHERE name=? AND type='table'",
                                 ('makina_visit_event' if visits else 'makina_progress',)).fetchone())

    @contextmanager
    def snapshot(self):
        """Hold a consistent read snapshot without reserving a SQLite writer."""
        if 'TAIKO_DA2_RUN_ID' in os.environ:
            from da2.growth import ledger
            with ledger(readonly=True) as conn:
                yield conn
            return
        if not self.path.exists():
            yield None
            return
        self._prepare()
        conn = sqlite3.connect(self.path.absolute().as_uri() + '?mode=ro', uri=True,
                               isolation_level=None, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            trace_sqlite(conn)
            conn.execute('BEGIN')
            yield conn if self._ready(conn) else None
        finally:
            conn.close()

    @contextmanager
    def transaction(self, *, receipt=False, recheck=None):
        if 'TAIKO_DA2_RUN_ID' in os.environ:
            from da2.growth import ledger

            def before_retry():
                count('growth_lock_retries')
                if recheck is not None:
                    recheck()

            # An ACK already has its own retry and recovery protocol.
            # Pre-send claims and regular writes can retry acquisition.
            retry = before_retry if not receipt or recheck is not None else None
            with ledger(before_retry=retry) as conn:
                yield conn
            return
        if receipt and not self.path.exists():
            yield None
            return
        self._prepare()
        conn = sqlite3.connect(self.path.absolute().as_uri() + '?mode=rw', uri=True,
                               isolation_level=None, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            trace_sqlite(conn)
            conn.execute('PRAGMA foreign_keys=ON')
            with phase('sqlite.write_lock_wait'):
                conn.execute('BEGIN IMMEDIATE')
            with phase('sqlite.write_lock_held'):
                if receipt:
                    # A held recommendation may predate the ledger. Never
                    # create a player or run a migration just to count a view.
                    if not self._ready(conn, visits=True):
                        yield None
                        return
                else:
                    migrate(conn)
                yield conn
                conn.commit()
        finally:
            # SQLite also rolls back on close after process loss or BaseException.
            conn.close()


def activity(conn, player, week, kind, now, reason, reference, mission=None):
    conn.execute('INSERT INTO activity(player,week,kind,mission_id,at,reason,reference) '
                 'VALUES(?,?,?,?,?,?,?)', (player, week, kind, mission, now, reason, reference))


def credit(conn, player, cycle, rules, kind, entitlement, now, reason, reference, *,
           raw=0, exp=0, sand=0, bond=0, tier=None, mission=None, evidence=None):
    cursor = conn.execute(
        'INSERT INTO reward(player,week,kind,entitlement,tier,mission_id,evidence_id,raw,exp,sand,bond,'
        'at,reason,reference,rule_version,normalization_version) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) '
        'ON CONFLICT(player,week,entitlement) DO NOTHING',
        (player, cycle['week'], kind, entitlement, tier, mission, evidence, raw, exp, sand, bond, now,
         reason, reference, rules['version'], rules['normalization_version']))
    if cursor.rowcount:
        if exp or sand or bond:
            conn.execute('UPDATE profile SET exp=exp+?,sand=sand+?,bond=bond+? WHERE player=?',
                         (exp, sand, bond, player))
            label = f'T{tier} ' if tier else ''
            summary = f'{reason}，{label}EXP +{exp}、星砂 +{sand}、羁绊 +{bond}'
            activity(conn, player, cycle['week'], kind, now, summary, reference)
        return cursor.lastrowid


def balances(conn, player):
    row = conn.execute('SELECT COALESCE(SUM(exp),0) exp, COALESCE(SUM(sand),0) sand, '
                       'COALESCE(SUM(bond),0) bond FROM reward WHERE player=?', (player,)).fetchone()
    return dict(row)


def crown_state(conn, player):
    return dict(conn.execute('SELECT chart, MAX(stage) FROM crown_milestone WHERE player=? '
                             'GROUP BY chart', (player,)))
