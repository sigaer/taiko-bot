"""Verify a physical backup and post-backup archived WAL on a separate local recovery cluster."""
import argparse
from contextlib import closing
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from uuid import uuid4

import psycopg2

from .production import DATABASE, SOCKET, PORT
from .schema import preflight
from ..db import DOMAINS

BIN = Path('/opt/taiko-pg/16.16/bin')
SPOOL = Path('/var/lib/taiko-da2-wal')
# score.document_node was dropped with the pre-slim score tables on 2026-12-18.
# Besides old score documents it held the imported sql_backup documents of
# taiko_source_lifecycle, so that one import can no longer be compared with its
# fingerprint. The other score imports have no documents and still are. Any
# other domain without its document_node is a failed restore, not a retirement.
RETIRED_DOCUMENTS = {'score': {'taiko_source_lifecycle'}}
SLIM = ('song', 'chart', 'song_external_id', 'score_source', 'score_snapshot', 'chart_score')


def check(ok):
    if not ok:
        raise RuntimeError('physical restore guard failed')


def schema(cur):
    result = {}
    for domain in DOMAINS:
        cur.execute(f'SELECT version,checksum FROM {domain}.schema_history ORDER BY version')
        result[domain] = cur.fetchall()
    return hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()


def imported_rows(cur, fields):
    """Reproduce the original core projection in PG column order.

    The run and partition are metadata. Columns added for live writes after
    import (e.g. sync arrays and outcomes) were never part of its fingerprint.
    """
    columns = [c.name.removesuffix('_document') for c in cur.description[2:]]
    selected = [i for i, name in enumerate(columns) if name in fields]
    check(sorted(columns[i] for i in selected) == sorted(fields))
    return [tuple(row[i + 2] for i in selected) for row in cur]


def verify_viewer(cur):
    from da2_identity.delta import EXTENSIONS, SOURCE
    from da2_identity.core_delta import GROUPS
    from da2.engine import fingerprint

    total = batches = 0
    for table in EXTENSIONS:
        domain = SOURCE[table]['domain']
        cur.execute(f"""SELECT run_id,partition_key,expected_count,expected_hash FROM {domain}.partition
          JOIN {domain}.migration_run USING(run_id) WHERE source_system='viewer-extension'
          AND status='verified' AND split_part(source_snapshot,'/',1)=%s""", (table,))
        for run, key, count, digest in cur.fetchall():
            cur.execute(f'SELECT * FROM {domain}.{table} WHERE run_id=%s AND partition_key=%s', (run,key))
            # Extension imports also predate fields added by the live Viewer.
            rows = imported_rows(cur, SOURCE[table]['fields'])
            if fingerprint({table: rows}) != (count, digest):
                raise RuntimeError(f"Restored Viewer extension fingerprint mismatch in {domain}.{table}")
            total += count
            batches += 1
    nodes = skipped = 0
    for domain, names in GROUPS.items():
        cur.execute(f"""SELECT run_id,partition_key,expected_count,expected_hash FROM {domain}.partition
          JOIN {domain}.migration_run USING(run_id) WHERE source_system='viewer-core' AND status='verified'""")
        for run,key,count,digest in cur.fetchall():
            prefix, table, page = key.split('/')
            check(prefix == 'core' and table in names and page.isdigit())
            retired = RETIRED_DOCUMENTS.get(domain)
            if retired is not None and table in retired:
                skipped += 1
                continue
            rows = {'document_node': []}
            for name in (table,) if retired is not None else (table, 'document_node'):
                cur.execute(f'SELECT * FROM {domain}.{name} WHERE run_id=%s AND partition_key=%s', (run,key))
                if name == 'document_node':
                    rows[name] = [row[2:] for row in cur]
                else:
                    rows[name] = imported_rows(cur, SOURCE[name]['fields'])
            if fingerprint(rows) != (count,digest):
                raise RuntimeError(f"Restored Viewer core fingerprint mismatch in {domain}.{table}, page {page}")
            total += len(rows[table])
            nodes += len(rows['document_node'])
            batches += 1
    from da2_identity.native_delta import TABLES, fields, readback
    for domain,tables in TABLES.items():
        cur.execute(f"""SELECT run_id,partition_key,expected_count,expected_hash FROM {domain}.partition
          JOIN {domain}.migration_run USING(run_id) WHERE source_system='viewer-native' AND status='verified'""")
        for run,key,count,digest in cur.fetchall():
            prefix,table = key.split('/')
            check(prefix == 'native' and table in tables)
            check(readback(cur,domain,table,fields(cur,domain,table),run) == (count,digest))
            total += count
            batches += 1
    from . import hiroba_vault
    cur.execute("""SELECT run_id,expected_count,expected_hash FROM principal.partition
       JOIN principal.migration_run USING(run_id) WHERE source_system='viewer-vault' AND status='verified'""")
    for run,count,digest in cur.fetchall():
        check(fingerprint({hiroba_vault.TABLE: hiroba_vault.readback(cur,run)}) == (count,digest))
        total += count
        batches += 1
    print('restored document nodes', nodes, 'imports with retired documents', skipped, flush=True)
    print('restored verified Viewer batches', batches, 'rows', total, flush=True)


def business_digest(cur):
    """Closed-window physical comparison, including projected rows and raw objects.

    Only hashes leave the process. Binary COPY preserves types and NULLs and
    streams into the hash without creating another file or database.
    """
    from psycopg2 import sql
    from .access import BUDGET

    cur.execute("SELECT login,run_id FROM da2_endpoint.business_grant")
    grants = dict(cur)
    check(set(grants) == {'taiko_' + s for s in BUDGET} and len(set(grants.values())) == 1)
    run = next(iter(grants.values()))
    cur.execute("SELECT count(*) FROM pg_roles WHERE rolcanlogin AND rolname<>'taiko_db_admin'")
    check(cur.fetchone() == (0,))
    domains = sorted({d for _, names in BUDGET.values() for d in names})
    cur.execute("""SELECT n.nspname,c.relname,ARRAY(
            SELECT a.attname FROM pg_index i
            CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum,pos)
            JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.attnum
            WHERE i.indrelid=c.oid AND i.indisprimary AND i.indisvalid AND k.pos<=i.indnkeyatts
            ORDER BY k.pos)
        FROM pg_class c JOIN pg_namespace n ON c.relnamespace=n.oid
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='run_id' AND NOT a.attisdropped
        WHERE n.nspname=ANY(%s) AND c.relkind IN ('r','p') AND NOT c.relispartition
        ORDER BY n.nspname,c.relname""", (domains,))
    tables = cur.fetchall()
    check({r[0] for r in tables} == set(domains))

    class Sink:
        def __init__(self):
            self.h = hashlib.sha256()

        def write(self, chunk):
            self.h.update(chunk)
            return len(chunk)

    aggregate = hashlib.sha256(run.encode())
    for domain, table, keys in tables:
        check(keys)
        query = sql.SQL("COPY (SELECT * FROM {} WHERE run_id={} ORDER BY {}) TO STDOUT (FORMAT binary)").format(
            sql.Identifier(domain, table), sql.Literal(run), sql.SQL(',').join(map(sql.Identifier, keys))
        )
        sink = Sink()
        cur.copy_expert(query, sink)
        aggregate.update(json.dumps([domain,table,keys,sink.h.hexdigest()]).encode())
    print('business tables',len(tables),'binary sha256',aggregate.hexdigest(),flush=True)
    return aggregate.hexdigest()


def verify_slim(cur):
    """Read the six tables that hold the live catalogue and scores from the restored copy.

    Their rows keep changing, so there is no fingerprint to compare with. What
    a restore must show is that every table is there, has rows, and that the
    references between them resolve.
    """
    cur.execute("SELECT to_regclass('da2_endpoint.business_grant')")
    if cur.fetchone() == (None,):
        return
    counts = {}
    for name in SLIM:
        cur.execute(f'SELECT count(*) FROM da2_slim.{name}')
        counts[name] = cur.fetchone()[0]
    check(all(counts.values()))
    cur.execute("""SELECT
        (SELECT count(*) FROM da2_slim.chart c
          WHERE NOT EXISTS (SELECT FROM da2_slim.song s WHERE s.id=c.song_id)),
        (SELECT count(*) FROM da2_slim.song_external_id e
          WHERE NOT EXISTS (SELECT FROM da2_slim.song s WHERE s.id=e.song_id)),
        (SELECT count(*) FROM da2_slim.chart_score v
          WHERE NOT EXISTS (SELECT FROM da2_slim.chart c WHERE c.id=v.chart_id)),
        (SELECT count(*) FROM da2_slim.chart_score v
          WHERE NOT EXISTS (SELECT FROM da2_slim.score_source s WHERE s.id=v.source_id)),
        (SELECT count(*) FROM da2_slim.score_snapshot n
          WHERE NOT EXISTS (SELECT FROM da2_slim.score_source s WHERE s.id=n.source_id)),
        (SELECT count(*) FROM da2_slim.score_source s WHERE s.last_snapshot_key IS NOT NULL
          AND NOT EXISTS (SELECT FROM da2_slim.score_snapshot n
                          WHERE n.source_id=s.id AND n.snapshot_key=s.last_snapshot_key))""")
    check(cur.fetchone() == (0,) * 6)
    print('restored slim tables', json.dumps(counts, sort_keys=True), flush=True)


def verify_runtime(cur):
    """Recover the authorized run and compare its business receipts, never the login secrets."""
    cur.execute("SELECT to_regclass('da2_endpoint.business_grant')")
    if cur.fetchone() == (None,):
        return
    from .access import BUDGET
    cur.execute('SELECT login,run_id FROM da2_endpoint.business_grant')
    grants = dict(cur)
    check(set(grants) == {'taiko_'+s for s in BUDGET} and len(set(grants.values())) == 1)
    run = next(iter(grants.values()))
    h = hashlib.sha256()
    count = 0
    for domain in sorted({d for _,names in BUDGET.values() for d in names}):
        cur.execute(f"""SELECT partition_key,actual_hash,imported_count FROM {domain}.partition
                     JOIN {domain}.migration_run USING(run_id) WHERE run_id=%s AND source_system='runtime'
                     AND status='verified' AND actual_hash=expected_hash AND imported_count=expected_count
                     ORDER BY partition_key""",(run,))
        pages = cur.fetchall()
        check(('runtime','runtime',0) in pages)
        h.update(repr((domain,pages)).encode())
        count += len(pages)
    for domain in ('portfolio','score'):
        cur.execute(f"""SELECT scope_key,logical_hash,projected_hash,rows FROM {domain}.live_shard_source
                    WHERE run_id=%s AND source_run<>run_id ORDER BY scope_key""",(run,))
        h.update(repr(cur.fetchall()).encode())
    cur.execute('SELECT rows,projected_hash FROM growth.ledger_source WHERE run_id=%s',(run,))
    h.update(repr(cur.fetchall()).encode())
    print('restored runtime',run,'partitions',count,'receipt root',h.hexdigest(),flush=True)


def connect(directory, port):
    return closing(psycopg2.connect(host=str(directory), port=port, dbname=DATABASE,
                                   connect_timeout=4, user='taiko_db_admin', options='-c search_path=pg_catalog'))


def verify_segment(path):
    """Read the full gzip stream including its CRC, bounding decompression."""
    check(path.resolve(strict=True) == path and path.is_file())
    with gzip.open(path, 'rb') as stream:
        check(len(stream.read(2**24 + 1)) == 2**24)


def archive_point(conn, marker):
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("SELECT pg_walfile_name(pg_create_restore_point(%s))", (marker,))
        name = cur.fetchone()[0]
        segment = SPOOL / (name + '.gz')
        cur.execute('SELECT pg_switch_wal()')
    for _ in range(150):
        if segment.is_file():
            verify_segment(segment)
            return name
        time.sleep(0.2)
    raise RuntimeError("archive not ready")


def restore(root, expected, digest, marker, *, business=None):
    data = root / 'db'
    # Use a private config. Never inherit a primary's service, archive command or endpoint.
    config = root / 'probe.conf'
    config.write_text(f"""listen_addresses=''
port=55439
unix_socket_directories='{root}'
unix_socket_permissions=0700
cluster_name='taiko-restore'
max_connections=112
shared_buffers='32MB'
max_wal_size='256MB'
archive_mode=off
hba_file='/etc/taiko-da2/pg_hba.conf'
ident_file='/etc/taiko-da2/pg_ident.conf'
restore_command='test -f "{SPOOL}/%f.gz" && /usr/bin/gzip -dc -- "{SPOOL}/%f.gz" > "%p"'
recovery_target_name='{marker}'
recovery_target_action='pause'
hot_standby=on
""")
    check(not any(line.strip() and not line.lstrip().startswith('#')
                  for line in (data / 'postgresql.auto.conf').read_text().splitlines()))
    (data / 'recovery.signal').touch(exist_ok=False)
    control = [BIN / 'pg_ctl', '-D', data, '-w', '-t', '45']
    subprocess.run([*control, '-l', root / 'log', '-o', f'-c config_file={config}', 'start'], check=True)
    try:
        with connect(root, 55439) as copy, copy.cursor() as cur:
            # The server can accept read-only connections long before it
            # replays a full day's archived WAL up to the named point.
            deadline = time.monotonic() + 300
            while True:
                cur.execute("""SELECT system_identifier::text,current_setting('data_directory'),
                               current_setting('cluster_name'),pg_is_in_recovery(),pg_get_wal_replay_pause_state()
                               FROM pg_control_system()""")
                state = cur.fetchone()
                check(state[:4] == (expected, str(data), 'taiko-restore', True))
                if state[-1] == 'paused':
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError("PostgreSQL did not pause at the restore point within five minutes")
                time.sleep(0.5)
            check(schema(cur) == digest)
            verify_viewer(cur)
            verify_runtime(cur)
            verify_slim(cur)
            if business is not None:
                check(business_digest(cur) == business)
            check(marker in (root / 'log').read_text())
    finally:
        subprocess.run([*control, '-m', 'fast', 'stop'], check=True)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--scope', required=True, choices=['taiko-full'])
    parser.add_argument('--system-id', required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    import pwd
    check(os.getuid() == pwd.getpwnam('taiko-pg').pw_uid)
    check(not any(k.startswith(('PG','TAIKO_DB_','DA2_TEST_')) for k in os.environ))
    check(Path('/etc/taiko-da2/maintenance').is_file() and SPOOL.resolve(strict=True) == SPOOL)
    os.umask(0o077)
    with connect(SOCKET, PORT) as conn:
        preflight(conn, args.system_id)
        with conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_tablespace WHERE spcname NOT IN ('pg_default','pg_global')")
            check(cur.fetchone()[0] == 0)
            digest = schema(cur)
        if args.dry_run:
            print('empty primary, private verification, pg_verifybackup and WAL replay', digest)
            return
        check([l.split(':')[0].strip() for l in Path('/proc/net/dev').read_text().splitlines()[2:]] == ['lo'])
        root = Path(tempfile.mkdtemp(dir='/var/tmp',prefix='taiko-restore.'))
        info = root.stat()
        check(root.resolve() == root and info.st_uid == os.getuid())
        print('probe', root, flush=True)
        subprocess.run([BIN/'pg_basebackup', '-w', '-h', SOCKET, '-p', str(PORT), '-U', 'taiko_db_admin',
                        '-D', root/'db', '-X', 'stream', '--checkpoint=fast', '--manifest-checksums=SHA256'],
                       check=True, timeout=180)
        subprocess.run([BIN/'pg_verifybackup', root/'db'], check=True, timeout=120)
        manifest = hashlib.sha256((root/'db/backup_manifest').read_bytes()).hexdigest()
        marker = 'taiko_' + uuid4().hex
        segment = archive_point(conn, marker)
    restore(root, args.system_id, digest, marker)
    check(root.parent == Path('/var/tmp') and os.path.samestat(info, root.lstat()))
    check(not (root/'db/postmaster.pid').exists() and shutil.rmtree.avoids_symlink_attacks)
    h = hashlib.sha256()
    for item in sorted(root.rglob('*')):
        check(not item.is_mount() and not item.is_symlink())
        if item.is_file():
            with item.open('rb') as fp:
                h.update(str(item.relative_to(root)).encode()+b'\0'+hashlib.file_digest(fp, 'sha256').digest())
    print(json.dumps(dict(path=str(root), bytes=int(subprocess.check_output(['du','-sB1',root]).split()[0]),
                          sha256=h.hexdigest(), schema=digest, manifest=manifest, wal=segment,
                          recovery_point=marker, reason='Owner storage item 8, verified empty-cluster probe')),
          flush=True)
    shutil.rmtree(root)


if __name__ == '__main__':
    main()
