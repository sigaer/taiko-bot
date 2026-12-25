"""Import bounded historical Makina receipts, one immutable file per partition.

The caller supplies the approved snapshot path and owner coordinates. A path,
account hash or chart ID alone never grants a business action or reward.
"""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from uuid import UUID

from taiko_bot.makina import display_receipts as displays, hiroba_receipts as hiroba
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.makina_display import assigned_cards, valid_card
from taiko_bot.portfolio.outcomes import row_chart_id

from .db import transaction
from .engine import fingerprint
from .growth import portfolio, save_cards, write_proof
from .relations import unique
from .runtime import run_id
from .slim.repository import names_object


_SOURCES = {
    'display_receipt': ('growth', 'ledger_row', displays._MAX_CARD_BYTES),
    'hiroba_receipt': ('score', 'export_line', hiroba._MAX_BYTES),
}


def _partition(kind, owner):
    if any(not isinstance(key, str) or not key for key in owner):
        raise ValueError('explicit receipt owner required')
    return kind + '/' + digest(owner)


def _file(path, limit):
    path = Path(path).absolute()
    if path != path.resolve(strict=True):
        raise ValueError('indirect receipt path')
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > limit:
            raise ValueError('unsupported receipt file')
        raw = stream.read(limit + 1)
        after = path.lstat()
        if (len(raw) != before.st_size or not os.path.samestat(before, after)
                or before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns):
            raise ValueError('unstable receipt file')
    return raw


def _check_display(saved, player, batch, action):
    card = saved['action']
    if (set(saved) != {'account', 'action', 'checksum'} or saved['account'] != digest(player)
            or saved['checksum'] != digest([saved['account'], card])
            or card['actionId'] != action or card['batchId'] != batch
            or type(card['sequence']) is not int or card['sequence'] < 0
            or not all(isinstance(card[key], str) and card[key] for key in displays._SCOPE if key != 'sequence')
            or not valid_card({key: value for key, value in card.items() if key not in displays._SCOPE})):
        raise ValueError('invalid display receipt')


def _check_hiroba(saved, player, commit):
    header = saved['header']
    charts = saved['charts']
    if (set(saved) != {'header', 'charts'} or not isinstance(charts, dict) or not charts
            or set(header) != {'schema', 'account', 'sequence', 'commit', 'source', 'object'}
            or type(header['schema']) is not int or header['schema'] != 1
            or header['account'] != digest(player) or header['source'] != 'hiroba'
            or type(header['sequence']) is not int or header['sequence'] < 0
            or header['commit'] != commit or not re.fullmatch('[a-f0-9]{32}', commit)
            or not re.fullmatch('[a-f0-9]{64}', header['object'])):
        raise ValueError('invalid Hiroba header')
    for chart, entry in charts.items():
        if (not re.fullmatch('song:[0-9]+:course:[0-9]+', chart)
                or set(entry) != {'row', 'proof'} or not re.fullmatch('[a-f0-9]{64}', entry['row'])
                or not entry['proof'] or hiroba._proof(entry['proof']) != entry['proof']):
            raise ValueError('invalid Hiroba chart evidence')


def _decode(kind, raw, owner):
    saved = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
    validator = _check_display if kind == 'display_receipt' else _check_hiroba
    validator(saved, *owner)
    return saved


def _stage(engine, path, kind, owner, suffix, expected_sha256):
    domain, table, limit = _SOURCES[kind]
    if engine.domain != domain:
        raise ValueError('wrong receipt domain')
    key = _partition(kind, owner)
    try:
        raw = _file(path, limit)
    except (OSError, RuntimeError, ValueError):
        return engine.block(key, 'invalid_receipt_file')
    checksum = sha256(raw).hexdigest()
    issues = []
    if expected_sha256 is not None and checksum != expected_sha256:
        issues.append(('receipt_source_hash', checksum))
    if Path(path).parts[-len(suffix):] != suffix:
        issues.append(('receipt_path_scope', checksum))
    try:
        _decode(kind, raw, owner)
    except (AttributeError, KeyError, RecursionError, TypeError, ValueError):
        issues.append(('receipt_invalid', checksum))
    return engine.load(key, {table: [(kind, 0, checksum, raw)]}, issues)


def import_display(engine, path, player, batch, action, *, expected_sha256=None):
    suffix = 'recommendation-displays', digest([player, batch]), digest(action) + '.json'
    return _stage(engine, path, 'display_receipt', (player, batch, action), suffix, expected_sha256)


def import_hiroba(engine, path, player, commit, *, expected_sha256=None):
    suffix = 'hiroba-observations', digest(player), commit + '.json'
    return _stage(engine, path, 'hiroba_receipt', (player, commit), suffix, expected_sha256)


@contextmanager
def _verified(conn, source, kind, owner):
    domain, table, limit = _SOURCES[kind]
    source = str(UUID(str(source)))
    key = _partition(kind, owner)
    if not run_id() or run_id() == source:
        raise ValueError('separate active receipt run required')
    with transaction(conn, domain, 'loader') as reader:
        reader.execute(f"""SELECT expected_hash,digest,original_bytes
            FROM {domain}.partition p JOIN {domain}.{table} r USING(run_id,partition_key)
            WHERE run_id=%s AND partition_key=%s AND relation_name=%s AND ordinal=0
            AND p.status='verified' AND p.expected_count=1 AND p.difference_count=0 FOR SHARE OF p""",
            (source, key, kind))
        row = reader.fetchone()
        if row is None:
            raise ValueError('unverified receipt partition')
        expected, checksum, raw = row
        if (len(raw) > limit or sha256(raw).hexdigest() != checksum
                or fingerprint({table: [(kind, 0, checksum, raw)]}) != (1, expected)):
            raise ValueError('receipt changed after verification')
        saved = _decode(kind, bytes(raw), owner)
        result = dict(source_run=source, run_id=run_id(), partition_key=key, source_sha256=checksum,
                      byte_size=len(raw), projected_hash=digest(saved))
        yield saved, result


def promote_display(conn, source_run, player, batch, action):
    with _verified(conn, source_run, 'display_receipt', (player, batch, action)) as (saved, result):
        with portfolio(player, readonly=True) as db:
            row = db.execute("SELECT snapshot,sequence,fingerprint,material->>'catalogRevision',"
                             "state->'assignedIds' FROM batches WHERE id=?", (batch,)).fetchone()
            cards = assigned_cards(db, batch, [action])
            if not row or not cards or action not in (json.loads(row[4]) if row[4] else []):
                raise ValueError('missing historical recommendation assignment')
            expected = dict(cards[0], batchId=batch, publicationId=row[0], sequence=row[1],
                            fingerprint=row[2], catalogRevision=row[3])
            if digest(expected) != digest(saved['action']):
                raise ValueError('display differs from frozen recommendation')
        inserted = save_cards(player, batch, [(action, json.dumps(saved['action']), saved['checksum'])])
        return dict(result, resumed=not inserted)


def promote_hiroba(conn, source_run, store, commit):
    if not store.repository or store.repository.run != run_id():
        raise ValueError('active PostgreSQL publication store required')
    player = store.identity
    with _verified(conn, source_run, 'hiroba_receipt', (player, commit)) as (saved, result):
        with store.shared():
            manifest = store.repository.receipt(commit)
            reference = manifest['files'].get('current')
            if ('dependencyHash' in manifest or not reference
                    or not names_object(store.repository.cursor, player, commit, saved['header']['object'])
                    or manifest['sequence'] != saved['header']['sequence']):
                raise ValueError('Hiroba receipt differs from historical publication')
            current = json.loads(store.read_object(reference), object_pairs_hook=unique)
            meta = current.get('_meta') or {}
            if (meta.get('source') != 'hiroba' or str(meta.get('source_account')) != player
                    or meta.get('merge_topology') or meta.get('mergeTopology') or meta.get('member_ids')):
                raise ValueError('unverified Hiroba source')
            seen = set()
            for row in current['songs']:
                chart = row_chart_id(row)
                if chart in saved['charts']:
                    if chart in seen or hiroba._row_hash(chart, row) != saved['charts'][chart]['row']:
                        raise ValueError('ambiguous or changed Hiroba observation')
                    seen.add(chart)
            if seen != saved['charts'].keys():
                raise ValueError('missing Hiroba observation')
            inserted = write_proof(player, commit, json.dumps(saved).encode())
            return dict(result, resumed=not inserted, charts=len(seen))
