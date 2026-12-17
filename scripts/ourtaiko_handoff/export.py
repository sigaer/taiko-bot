"""Generate one standalone transactional SQL migration from a read-only PG snapshot."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import UUID, uuid4

import psycopg2
from psycopg2.extras import Json

from taiko_bot.catalog_identity import normalize_score_payload
from .model import METRICS, project_catalog, project_score, optional_integer
from .source import catalog, snapshots
from da2.score_repo import ScoreRepository


def owners(path):
    rows = json.loads(Path(path).read_text(encoding='utf-8')) if path else []
    if not isinstance(rows, list):
        raise ValueError('owner mapping must be an array')
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {'source_id','ourtaiko_user_id','account_kind','region'}
                or not isinstance(row['source_id'], str)
                or not re.fullmatch(r'[0-9A-Za-z_-]{1,128}', row['source_id'])
                or not isinstance(row['ourtaiko_user_id'], str) or not row['ourtaiko_user_id'].strip()
                or row['account_kind'] not in ('real','manual','merged')
                or row['region'] not in ('cn','overseas','unknown') or row['source_id'] in seen):
            raise ValueError('invalid or duplicate owner mapping')
        seen.add(row['source_id'])
    return rows


class Writer:
    def __init__(self, cursor, stream, batch):
        self.cursor, self.stream, self.batch = cursor, stream, batch
        self.counts = Counter()

    def insert(self, table, columns, values):
        # All SQL identifiers are application literals. Every data value is driver-quoted.
        values = tuple(Json(v, dumps=lambda x: json.dumps(x, ensure_ascii=False, allow_nan=False))
                       if isinstance(v, (dict, list)) else v for v in (self.batch, *values))
        statement = f"INSERT INTO ourtaiko_handoff.{table} (batch_id,{columns}) VALUES ({','.join(['%s']*len(values))});\n"
        self.stream.write(self.cursor.mogrify(statement, values).decode(self.cursor.connection.encoding))
        self.counts[table] += 1


def generate(cursor, stream, run, owner_rows, *, history=False, allow_unmapped=False):
    revision, digest, songs = catalog(cursor, run)
    by_id, charts, identifiers, aliases = project_catalog(songs)
    cursor.execute('SELECT legacy_id,current_id FROM catalog.song_alias WHERE run_id=%s', (run,))
    if dict(cursor.fetchall()) != aliases:
        raise ValueError('catalog aliases differ from the production identity map')
    batch = str(uuid4())
    stream.write('BEGIN;\nSET LOCAL standard_conforming_strings=on;\nSET LOCAL client_encoding=\'UTF8\';\n')
    stream.write(Path(__file__).with_name('schema.sql').read_text(encoding='utf-8')+'\n')
    stream.write(cursor.mogrify('INSERT INTO ourtaiko_handoff.batch VALUES (%s,%s,%s,%s,%s,1);\n',
        (batch, run, revision, digest, datetime.now(timezone.utc))).decode(cursor.connection.encoding))
    writer = Writer(cursor, stream, batch)
    for sid, song in by_id.items():
        writer.insert('song', 'id,nijiiro_id,title,title_jp,metadata',
            (sid, optional_integer(song.get('nijiiro_id')), str(song.get('song_name') or ''),
             str(song.get('song_name_jp') or ''), song))
    for namespace, value, sid in identifiers:
        writer.insert('song_id', 'namespace,external_id,song_id', (namespace, value, sid))
    for key, (stars, notes, metadata) in sorted(charts.items()):
        writer.insert('chart', 'song_id,course,side,stars,notes,metadata', (*key, stars, notes, metadata))
    docs = ScoreRepository.current_documents(cursor, run, [row['source_id'] for row in owner_rows]) if owner_rows else {}
    if set(docs) != {row['source_id'] for row in owner_rows}:
        raise ValueError('an explicitly mapped source has no verified current document')
    for owner in owner_rows:
        sid = owner['source_id']
        doc = docs[sid]
        writer.insert('source_account', 'source_id,ourtaiko_user_id,account_kind,region,authority_kind',
            (sid, owner['ourtaiko_user_id'], owner['account_kind'], owner['region'], doc.kind))
        for key, kind, version, sha, state, basis, observed, mt, ct, payload, ordering in snapshots(cursor, doc, history):
            if not isinstance(payload, dict) or not isinstance(payload.get('songs', []), list):
                raise ValueError('invalid score snapshot')
            if state not in ('full','implicit_full','delta','unknown'):
                # history_snapshot.kind is a storage-origin tag in some releases;
                # derive the document state from its explicit full flag instead.
                meta = payload.get('_meta') or {}
                state = ('full' if meta.get('full') is True else 'delta' if meta.get('full') is False
                         else 'implicit_full' if all(k in payload for k in ('profile','achievement','songs')) else 'unknown')
            writer.insert('snapshot', 'source_id,snapshot_key,kind,revision,source_digest,state,time_basis,observed_at,mtime_ns,ctime_ns,payload,ordering',
                (sid,key,kind,version,sha,state,basis,observed,mt,ct,payload,ordering))
            # Current projection follows the same old-ID collision rule as production;
            # original snapshots (including songs_removed) remain intact in payload.
            rows = normalize_score_payload(payload, aliases)['songs'] if kind == 'current' else payload.get('songs', [])
            for ordinal, row in enumerate(rows):
                projected, issue = project_score(row, charts, aliases)
                if issue:
                    writer.insert('unresolved_score', 'source_id,snapshot_key,ordinal,reason,raw_row',
                                  (sid,key,ordinal,issue,Json(row)))
                else:
                    writer.insert('chart_score', 'source_id,snapshot_key,ordinal,song_id,course,side,'+','.join(METRICS)+',raw_row',
                                  (sid,key,ordinal,*projected,row))
    if writer.counts['unresolved_score'] and not allow_unmapped:
        raise ValueError('unmapped scores: export refused; review catalog or explicitly use --allow-unmapped')
    stream.write('COMMIT;\n')
    return {'batch': batch, **writer.counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-service', required=True, help='libpq service name, no URL or inline credentials')
    parser.add_argument('--source-run', required=True, type=UUID)
    parser.add_argument('--owners', type=Path, help='explicit mapping; absent means public catalog only')
    parser.add_argument('--include-history', action='store_true', help='preserve full/delta history documents, not play sessions')
    parser.add_argument('--allow-unmapped', action='store_true', help='retain unmatched records in unresolved_score')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    mapping = owners(args.owners)
    if args.include_history and not mapping:
        parser.error('--include-history requires --owners')
    output = args.output.absolute()
    if output.exists():
        parser.error('output already exists')
    fd, stage = tempfile.mkstemp(prefix='.ourtaiko-', dir=output.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream, closing(psycopg2.connect(service=args.source_service,
                application_name='ourtaiko-handoff-readonly', connect_timeout=10)) as conn:
            conn.set_session(readonly=True, isolation_level='REPEATABLE READ')
            with conn.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout='30s'; SET LOCAL lock_timeout='1s'")
                cur.execute("SELECT set_config('taiko.run_id',%s,true)", (str(args.source_run),))
                cur.execute("SHOW transaction_read_only")
                if cur.fetchone() != ('on',):
                    raise ValueError('source transaction is not read-only')
                result = generate(cur, stream, str(args.source_run), mapping,
                                  history=args.include_history, allow_unmapped=args.allow_unmapped)
            stream.flush()
            os.fsync(stream.fileno())
        # Exclusive link prevents accidental overwrite even when another exporter races.
        os.link(stage, output)
        print(json.dumps(result, sort_keys=True))
    finally:
        os.unlink(stage)


if __name__ == '__main__':
    main()
