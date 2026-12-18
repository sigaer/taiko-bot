"""Durable, chart-scoped source facts, independent of Publication garbage collection.

Enrollment is explicit under a Source lease. Collection must checkpoint committed
score inputs before deleting anything; failures stop collection, never the other
way around. No reward, account binding or recommendation policy lives here.
"""
from contextlib import closing, contextmanager
import hashlib
import json
import os
import sqlite3
import stat


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _path(store):
    return store.base / 'practice-evidence.sqlite3'


def _connect(store, *, create=False):
    path = _path(store)
    if create:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
    info = path.lstat()
    if path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError('Invalid practice evidence journal')
    conn = sqlite3.connect(path.absolute().as_uri() + ('?mode=rw' if create else '?mode=ro'), uri=True, timeout=15)
    app = conn.execute('PRAGMA application_id').fetchone()[0]
    version = conn.execute('PRAGMA user_version').fetchone()[0]
    if app == 0 and version == 0 and create and not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
        conn.execute('PRAGMA application_id=1413566533')
        conn.execute('PRAGMA user_version=1')
    elif (app, version) != (1413566533, 1):
        conn.close()
        raise ValueError('Unknown practice evidence schema')
    if create:
        conn.execute('PRAGMA synchronous=FULL')
        conn.execute('CREATE TABLE IF NOT EXISTS watch (chart TEXT PRIMARY KEY,start_sequence INTEGER NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS receipt (publication TEXT PRIMARY KEY,sequence INTEGER UNIQUE NOT NULL,'
                     'manifest TEXT NOT NULL,meta TEXT NOT NULL,checksum TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS chart (publication TEXT NOT NULL,chart TEXT NOT NULL,rows TEXT NOT NULL,'
                     'checksum TEXT NOT NULL,PRIMARY KEY(publication,chart))')
    return conn


@contextmanager
def _journal(store, *, write=False, checkpoint=False):
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        from da2.growth import practice
        with practice(store, write=write, checkpoint=checkpoint) as db:
            yield db
        return
    with closing(_connect(store, create=write)) as db, db:
        if not write:
            db.execute('BEGIN')
        yield db


def enroll(store, charts, sequence):
    store._require_lock()
    if not charts:
        return
    with _journal(store, write=True) as conn:
        earliest = ('LEAST(live_watch.start_sequence,excluded.start_sequence)' if getattr(conn, 'postgres', False)
                    else 'MIN(start_sequence,excluded.start_sequence)')
        conn.executemany('INSERT INTO watch VALUES(?,?) ON CONFLICT(chart) DO UPDATE SET '
                         'start_sequence=' + earliest,
                         ((chart, sequence) for chart in sorted(charts)))


def _row_charts(row):
    if not isinstance(row, dict):
        return set()
    try:
        course = int(row.get('level', ''))
    except (TypeError, ValueError):
        return set()
    result = set()
    for field in ('song_no', 'song_id'):
        value = row.get(field)
        if isinstance(value, (str, int)) and not isinstance(value, bool) and str(value).isascii() and str(value).isdecimal():
            result.add(f'song:{int(value)}:course:{course}')
    return result


def checkpoint(store, head):
    """Called with EX before GC. Already committed inputs stay until consumed as facts."""
    if ('TAIKO_DA2_RUN_ID' not in os.environ and not _path(store).is_file()) or head is None:
        return
    store._require_lock(write=True)
    with _journal(store, write=True, checkpoint=True) as conn:
        watches = dict(conn.execute('SELECT chart,start_sequence FROM watch'))
        view = store.reader()
        while watches and view is not None:
            manifest = view.manifest
            wanted = {chart for chart, start in watches.items() if start <= manifest['sequence']}
            if not wanted:
                break
            present = {chart for (chart,) in conn.execute('SELECT chart FROM chart WHERE publication=?', (manifest['commitId'],))}
            missing = wanted - present
            if not missing:
                break
            if 'current' not in manifest['files'] or 'dependencyHash' in manifest:
                break
            current = json.loads(view.current_raw())  # validates the native object hash
            if not isinstance(current, dict) or not isinstance(current.get('songs'), list):
                raise ValueError('Invalid practice score input')
            raw_manifest, meta = _json(manifest), _json(current.get('_meta'))
            header = (manifest['commitId'], manifest['sequence'], raw_manifest, meta, _hash(raw_manifest+'\n'+meta))
            conn.execute('INSERT INTO receipt VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING', header)
            found = conn.execute('SELECT * FROM receipt WHERE publication=?', (manifest['commitId'],)).fetchone()
            if found != header:
                raise ValueError('Conflicting practice evidence receipt')
            selected = {chart: [] for chart in missing}
            for index, row in enumerate(current['songs']):
                for chart in _row_charts(row) & missing:
                    selected[chart].append([index, row])
            for chart in sorted(missing):
                rows = _json(selected[chart])
                conn.execute('INSERT INTO chart VALUES(?,?,?,?)', (manifest['commitId'], chart, rows, _hash(rows)))
            # Missing old receipts cannot be recreated, but every future head
            # has now been checkpointed before any deletion can take place.
            try:
                view = view.parent(max_metadata_bytes=8 * 1024**2)
            except (OSError, ValueError, RuntimeError):
                break


def read(store, anchor_sequence, anchor_publication, end_sequence, charts):
    """Read a complete committed chain without the live archive's generation limit."""
    if ('TAIKO_DA2_RUN_ID' not in os.environ and not _path(store).is_file()):
        return None
    with _journal(store) as conn:
        if getattr(conn, 'postgres', False) and not conn.execute('SELECT 1 FROM watch LIMIT 1').fetchone():
            return None
        result, previous = [], anchor_publication
        records = conn.execute('SELECT sequence,publication,manifest,meta,checksum FROM receipt '
                               'WHERE sequence>? AND sequence<=? ORDER BY sequence', (anchor_sequence, end_sequence))
        expected = anchor_sequence + 1
        for sequence, publication, raw_manifest, raw_meta, checksum in records:
            if sequence != expected or checksum != _hash(raw_manifest+'\n'+raw_meta):
                return None
            manifest = json.loads(raw_manifest)
            if (manifest['commitId'] != publication or manifest['sequence'] != sequence
                    or manifest.get('previousCommitId') != previous):
                return None
            rows, covered = {}, set()
            for chart, raw, checksum in conn.execute('SELECT chart,rows,checksum FROM chart WHERE publication=?', (publication,)):
                if chart not in charts:
                    continue
                if _hash(raw) != checksum:
                    return None
                covered.add(chart)
                for index, row in json.loads(raw):
                    if index in rows and rows[index] != row:
                        return None
                    rows[index] = row
            if not charts <= covered:
                return None
            result.append((manifest, dict(_meta=json.loads(raw_meta), songs=[rows[index] for index in sorted(rows)])))
            previous, expected = publication, sequence + 1
        return tuple(result) if expected == end_sequence + 1 else None
