"""Disclosure control and read-only adapters for the R1.4 audit (no product imports)."""
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta
from hashlib import sha256
import importlib.metadata
import json
import os
from pathlib import Path
import sqlite3
import sys
from zoneinfo import ZoneInfo

ZONE = ZoneInfo('Asia/Shanghai')
SUPPRESSED = 'SUPPRESSED (<10 players or complementary)'
NI = 'NOT IDENTIFIABLE'


def count(n):
    return n if n == 0 or n >= 10 else SUPPRESSED


def partition(counts):
    """No margins, complementary suppression even for single small categories."""
    result = {str(k): count(v) for k, v in sorted(counts.items(), key=lambda kv: str(kv[0]))}
    if any(0 < v < 10 for v in counts.values()):
        large = [k for k, v in counts.items() if v >= 10]
        if large:
            result[str(min(large, key=lambda k: counts[k]))] = SUPPRESSED
    return result


def distribution(values, *, population=None):
    values = list(values)
    n = len(values)
    if n < 10:
        return {'n': count(n), 'status': NI if not n else SUPPRESSED}
    ordered = sorted(values)
    # Do not disclose a rare zero/nonzero complement through quantiles or sums.
    mode_n = Counter(values).most_common(1)[0][1]
    if (any(0 < v < 10 for v in Counter(bool(x) for x in values).values())
            or 0 < n-mode_n < 10):
        return {'n': count(n), 'status': SUPPRESSED}
    ps = {}
    for p in (10, 25, 50, 75, 90):
        at = (n - 1) * p / 100
        lo = int(at)
        ps[f'P{p}'] = round(ordered[lo] + (ordered[min(lo+1,n-1)]-ordered[lo])*(at-lo), 3)
    disclosed_n = SUPPRESSED if population is not None and 0 < population-n < 10 else n
    return {'n': disclosed_n, 'mean': round(sum(values)/n, 3), **ps}


def binary(n, total):
    return partition({'yes': n, 'no_or_unconfirmed': total - n})


def week_start(now):
    local = now.astimezone(ZONE)
    return int((local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def ro_sqlite(path):
    conn = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA query_only=ON')
    conn.execute('BEGIN')
    return conn


def connection():
    from taiko_bot.runtime.player.center.taiko_db import get_taiko_db_connection
    conn = get_taiko_db_connection()
    with conn.cursor() as cur:
        cur.execute('SET SESSION TRANSACTION READ ONLY')
    return conn


def principals():
    conn = connection()
    try:
        with conn.cursor() as cur:
            cur.execute('START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY')
            cur.execute('SELECT DISTINCT qq FROM bind ORDER BY SHA2(qq,256)')
            return [row[0] for row in cur.fetchall()]
    finally:
        conn.rollback()
        conn.close()


def runtime_environment():
    """Read only required routing variables from the running process; never print secrets."""
    import subprocess
    pid = int(subprocess.check_output(['systemctl','show','taiko-bot.service','-p','MainPID','--value']))
    env = dict(item.split(b'=',1) for item in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0') if b'=' in item)
    keys = ('TAIKO_CENTER_ROOT','TAIKO_USERDATA_DIR','TAIKO_MAKINA_STATE','TAIKO_R21_STATE','TAIKO_RUNTIME_ENV_FILE')
    for key in keys:
        if key.encode() in env:
            os.environ[key] = env[key.encode()].decode()
    center = Path(os.environ.get('TAIKO_CENTER_ROOT','/home/sigaer/taiko'))
    return dict(center=center, userdata=Path(os.environ.get('TAIKO_USERDATA_DIR') or center/'userdata'),
                songs=center/'songs', makina=Path(os.environ['TAIKO_MAKINA_STATE']),
                batch=Path(os.environ['TAIKO_R21_STATE']), service_pid=pid)


def install_write_fence(output):
    """Fail closed on filesystem mutations outside the audit output directory.

    SQLite native IO is additionally guarded by mode=ro + query_only (each connection).
    Shared Publication locks remain read-only. This hook never records private paths.
    """
    output = Path(output).resolve()
    def allowed(path):
        if isinstance(path, int):
            return False
        return Path(os.fsdecode(path)).resolve().is_relative_to(output)
    def audit(event, args):
        if event == 'open':
            path, mode, flags = args
            writing = bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND))
            if writing and not allowed(path):
                raise PermissionError('audit write fence')
        elif event in ('os.mkdir','os.remove','os.rmdir','os.chmod','os.chown','os.truncate','os.utime'):
            if not allowed(args[0]):
                raise PermissionError('audit mutation fence')
        elif event in ('os.rename','os.link','os.symlink'):
            if not all(allowed(p) for p in args[:2]):
                raise PermissionError('audit mutation fence')
        elif event == 'sqlite3.connect':
            if not str(args[0]).endswith('?mode=ro'):
                raise PermissionError('audit SQLite fence')
    sys.addaudithook(audit)


@contextmanager
def receipt_readonly():
    """Use the installed grant.actions contract, suppress its optional sidecar creation.

    Existing receipts still pass the original byte/identity/assignment validation.
    No in-memory fabricated receipt is supplied when one is missing.
    """
    from taiko_bot.makina import display_receipts
    from taiko_bot.portfolio.batch import BatchStore
    original = display_receipts.save_displays
    transaction = BatchStore._transaction
    display_receipts.save_displays = lambda *args, **kwargs: None
    @contextmanager
    def read_transaction(self, *, create=False, read=False):
        if create or not read:
            raise PermissionError('read-only audit batch access')
        db = ro_sqlite(self.path)
        try:
            yield db
        finally:
            db.close()
    BatchStore._transaction = read_transaction
    try:
        yield
    finally:
        display_receipts.save_displays = original
        BatchStore._transaction = transaction


def config_snapshot(root):
    from importlib.resources import files
    from taiko_bot.makina.economy import load_rules
    from taiko_bot.makina.collection_catalog import TITLES, ACHIEVEMENTS
    from taiko_bot.makina.legacy_catalog import MILESTONES, TITLE_ROWS
    base = files('taiko_bot.makina')
    names = ('rules.v1.json','plan.v1.json','achievements.v1.json','collection.v1.json','legacy_catalog.py')
    hashes = {}
    for name in names:
        raw = base.joinpath(name).read_bytes()
        source = (root/'taiko_bot/makina'/name).read_bytes()
        hashes[name] = {'installed_path': str(base.joinpath(name)), 'sha256': sha256(raw).hexdigest(),
                        'source_sha256': sha256(source).hexdigest(), 'equal': source == raw}
    rules = load_rules()
    shop = [dict(id=t.id, name=t.name, price=t.price) for t in TITLES if t.price is not None]
    return dict(version=importlib.metadata.version('taiko-bot'), files=hashes, rules=rules,
                plan=json.loads(base.joinpath('plan.v1.json').read_text()),
                achievements=[vars(a) for a in ACHIEVEMENTS], legacy=[vars(m) for m in MILESTONES],
                legacy_title_count=len(TITLE_ROWS), shop=shop, shop_total=sum(t['price'] for t in shop),
                stale_shop_total=sum(t['price'] for t in rules['shop']),
                configuration_policy='R1.4 shop uses collection_catalog.TITLES; production rules unchanged')


def write_json(folder, name, value):
    (folder / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
