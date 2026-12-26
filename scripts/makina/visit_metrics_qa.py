"""Read a closed synthetic QA world, or replay the small in-memory example.

Never opens a production service, score store, Publication or raw score object.
"""
import argparse
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3

from taiko_bot.makina.reward_weeks import SHANGHAI, WEEK, week_start
from taiko_bot.makina.schema import APPLICATION_ID, VERSION
from taiko_bot.portfolio.store_queries import has_growth, ready
from .visit_metrics import DAY, Sample, SheetCoverage, Visit, Window, report

_DIGEST = re.compile("[0-9a-f]{64}")


@contextmanager
def _read(path, root):
    # Do not create a missing database or read a live WAL as a frozen snapshot.
    if (path.resolve(strict=True) != path or not path.is_relative_to(root) or not path.is_file()
            or path.stat().st_nlink != 1 or any(Path(str(path) + s).exists() for s in ('-wal', '-journal'))):
        raise ValueError('Expected a closed, standalone database in the QA run')
    conn = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
    try:
        conn.execute('PRAGMA trusted_schema=OFF')
        conn.execute('PRAGMA query_only=ON')
        yield conn
    finally:
        conn.close()


def _sqlite_sheets(conn):
    """Only sheet ACKs with the owner's growth envelope prove personal delivery.

    Project keys in SQLite. Neither the candidate pool nor the observation
    counters in growth leave SQLite. Check the envelope against every
    scoped observation, including the binding at original send time.
    """
    if not ready(conn, 'bot_sheet_delivery'):
        return
    have_proof = has_growth(conn) and ready(conn, 'events') and ready(conn, 'batches')
    context = """
        b.snapshot,b.sequence,
        CASE WHEN json_valid(d.growth) THEN
            json_extract(d.growth,'$.version','$.player','$.batch','$.actions','$.binding',
                         '$.source','$.publication','$.sequence','$.request_key') END,
        CASE WHEN json_valid(d.growth) THEN
            (json_type(d.growth,'$.request_key') IS NULL OR json_type(d.growth,'$.request_key')='text')
            AND json_type(d.growth,'$.observations')='object' AND (
                SELECT min(CASE WHEN o.type='object' AND json_valid(e.body) THEN
                    json_extract(e.body,'$.playerId') IS json_extract(d.growth,'$.player') AND
                    json_extract(o.value,'$.chart') IS o.key AND
                    json_extract(o.value,'$.player','$.binding','$.authority','$.publication','$.sequence')
                    = json_extract(d.growth,'$.player','$.binding','$.source','$.publication','$.sequence')
                    ELSE 0 END)
                FROM json_each(d.growth,'$.actions') a
                LEFT JOIN events e ON e.batch=d.batch AND e.action=a.value
                    AND e.type='RecommendationDelivered' AND e.source=b.snapshot
                LEFT JOIN json_each(d.growth,'$.observations') o
                    ON o.key=CASE WHEN json_valid(e.body) THEN json_extract(e.body,'$.chartId') END
            ) END""" if have_proof else 'NULL,NULL,NULL,NULL'
    join = 'LEFT JOIN batches b ON b.id=d.batch' if have_proof else ''
    yield from conn.execute(f"""
            SELECT d.at,d.batch,d.actions,{context}
            FROM bot_sheet_delivery d {join} ORDER BY julianday(d.at),d.id""")


def _owned_receipts(rows, player):
    """Check each candidate envelope with the same rules on both stores."""
    for at, batch, actions, publication, sequence, body, scoped in rows:
        try:
            sent = datetime.fromisoformat(at)
            if sent.tzinfo is None:
                raise ValueError
            stamp = int(sent.timestamp())
        except (TypeError, ValueError, OverflowError):
            yield None, False, None
            continue
        try:
            ids = json.loads(actions)
            if ids == []:
                continue  # no playable chart was sent
            version, owner, key, shown, binding, source, snapshot, seq, request = json.loads(body)
            valid = (scoped and type(version) is int and version == 1 and owner == player and key == batch and shown == ids
                     and isinstance(ids, list) and all(isinstance(i, str) and i for i in ids)
                     and len(set(ids)) == len(ids) and isinstance(binding, str) and _DIGEST.fullmatch(binding)
                     and (request in (None, '') or isinstance(request, str) and _DIGEST.fullmatch(request))
                     and source in ('wahlap', 'hiroba', 'manual')
                     and publication and publication == snapshot and type(seq) is int and seq == sequence)
        except (TypeError, ValueError):
            valid, request = False, None
        yield stamp, valid, request


def _visits(conn, window):
    if not ready(conn, 'makina_visit'):
        return None, {}
    visits, held = [], {}
    # The ledger enforces UNIQUE(player, request_key). Only held queries
    # also need to be matched to acknowledgements in a recommendation shard.
    for *fields, reference, request in conn.execute("""
            SELECT player,delivered_at,id,page,subject,
                   score_key,
                   CASE WHEN request_key='' AND kind='visit' THEN 'unidentified' ELSE kind END,copy_id,
                   CASE WHEN page IN ('装备','清单') THEN reference END,
                   CASE WHEN kind='held_sheet' THEN request_key END
            FROM makina_visit WHERE delivered_at>=? AND delivered_at<?""", (window.since, window.visit_cutoff)):
        if not _DIGEST.fullmatch(fields[5] or ''):
            fields[5] = ''
        acted = json.loads(reference).get('action_at') if reference else None
        if acted is not None and (type(acted) is not int or not 0 < acted <= fields[1]):
            fields[4], acted = '', None  # impossible action clock, preserve only the visit
        row = Visit(*fields, action_at=acted)
        if row.kind != 'held_sheet':
            visits.append(row)
        elif request and window.includes(row.at):
            held[row.player, request] = row
    return tuple(visits), held


def _sqlite_scopes(root, folder):
    from taiko_bot.portfolio.batch import BatchStore

    for player in BatchStore.enrolled(folder):
        with _read(BatchStore(folder, player, makina_root=None).path, root) as conn:
            yield player, _sqlite_sheets(conn)


def _sheets(scopes, window, held_requests):
    """Keep the first successful sheet for an account and platform request.

    Initial query delivery and subsequent held-query retries live in different
    tables. A retry can cross Monday, so account/week deduplication alone is
    insufficient. New-sheet history is bounded by the observation cutoff.
    """
    if scopes is None:
        return None, SheetCoverage(), tuple(held_requests.values())
    valid, held = [], dict(held_requests)
    unverified = undated = repeated = legacy = unidentified = 0
    cutoff = min(window.week + WEEK, window.until)
    for player, rows in scopes:
        seen = set()
        # Keep ordering independent of offset notation and malformed clocks.
        receipts = sorted(_owned_receipts(rows, player), key=lambda row: row[0] or 0)
        for stamp, verified, request in receipts:
            if stamp is None:
                undated += 1
                continue
            if stamp >= cutoff:
                continue
            in_week = window.includes(stamp)
            if not verified:
                unverified += in_week
                continue
            if request == '':
                unidentified += in_week
                continue
            if request is not None:
                if request in seen:
                    repeated += in_week
                    continue
                seen.add(request)
                if held.pop((player, request), None):
                    repeated += 1
            if in_week:
                legacy += request is None
                valid.append((player, stamp))
    stats = SheetCoverage(unverified, undated, repeated, legacy, unidentified)
    return tuple(valid), stats, tuple(held.values())


def _letter_choices(conn, visit):
    """Resolve only the pointers on the first confirmed copy, even if the letter was later revised."""
    player = visit.player
    reference, = conn.execute('SELECT reference FROM makina_visit WHERE player=? AND id=?',
                              (player, visit.order)).fetchone()
    basis = json.loads(reference)
    if 'choices' in basis:
        for key in basis['choices']:
            if isinstance(key, str) and re.fullmatch('p[1-9][0-9]{0,18}', key):
                query = "SELECT chart FROM practice_event WHERE player=? AND kind='play' AND id=?"
                number = int(key[1:])
            elif type(key) is int:
                query, number = "SELECT json_extract(spec,'$.chart') FROM practice_target WHERE player=? AND id=?", key
            else:
                continue
            if 0 < number < 2**63:
                row = conn.execute(query, (player, number)).fetchone()
                if row and row[0]:
                    yield key, row[0]
        return
    # An older candidate stored only the revision. Never use a different revision's advice.
    row = conn.execute("SELECT payload,revision FROM makina_review WHERE player=? AND kind='week' AND start_at=?",
                       (player, int(visit.subject[5:]))).fetchone()
    if row and row[1] == basis.get('revision', 1):
        for item in json.loads(row[0]).get('next', ()):
            yield (f"p{item['play']}" if item.get('play') else item['target']), item['chart']


def _letters(conn, visits, window):
    """Match the first identified delivery for each player and letter in this window."""
    if visits is None or not ready(conn, 'makina_review'):
        return None
    opened = {}
    for visit in visits:
        if (visit.kind == 'visit' and visit.page == '回信' and window.includes(visit.at)
                and re.fullmatch('week/[0-9]{1,18}', visit.subject)):
            key = visit.player, visit.subject
            first = opened.get(key)
            if first is None or (visit.at, visit.order) < (first.at, first.order):
                opened[key] = visit
    return {key: tuple(_letter_choices(conn, first)) for key, first in opened.items()}


def _purchases(conn, window):
    """One row per piece. Older set-only receipts imply use of the non-title parts bought in that set."""
    from taiko_bot.makina.wardrobe_catalog import BY_ID

    result = []
    for player, at, item, version, source in conn.execute(
            'SELECT player,purchased_at,item_id,catalog_version,source_reference FROM purchase '
            'WHERE purchased_at>=? AND purchased_at<?', (window.week, min(window.week + WEEK, window.until))):
        result.append((player, at, item))
        if item in BY_ID and BY_ID[item].kind == 'title':
            continue
        prefix, suffix = f'catalog/{version}/', f'/{item}'
        if source.startswith(prefix) and source.endswith(suffix) and len(source) > len(prefix) + len(suffix):
            result.append((player, at, source[len(prefix):-len(suffix)]))
    return tuple(result)


def _practices(conn, window, charts=frozenset()):
    """Immutable attendance facts only. Observation time bounds availability, never play time."""
    from taiko_bot.makina import practice_revision
    from taiko_bot.makina.shared_experience_evidence import verify

    if not ready(conn, 'practice_event') or not ready(conn, 'practice_observation'):
        return None, {}, 0, ()
    rollout = week_start(window.since)
    baseline = rollout - 4 * WEEK
    prior, uncertain, plays, letters = defaultdict(set), set(), set(), set()
    # A clock flag alone is insufficient. Reuse the joint-memory verifier
    # on each immutable pair of scoped observations, never on a live score.
    rows = conn
    if not getattr(conn, 'postgres', False):
        rows = conn.cursor()
        rows.row_factory = sqlite3.Row
    for row in rows.execute(f"""
            SELECT e.*,o.started_at,o.baseline
            FROM practice_event e LEFT JOIN practice_observation o ON o.player=e.player AND o.chart=e.chart
            WHERE e.kind='play' AND e.observed_at>=? AND e.observed_at<?
            AND {practice_revision.successor('e', 'id', before_cutoff=True)} IS NULL""",
            (min(baseline, window.week), window.until, window.until)):
        player, week, at = row['player'], row['reward_week'], row['occurred_at']
        lower, upper = row['interval_start'], row['interval_end']
        fact = verify(row, now=window.until - 1, conn=conn)
        if fact and week is not None and baseline <= week < rollout and fact.observed_at < window.since:
            prior[player].add(week)
        if fact and row['grade'] == 'A' and at is not None:
            if window.includes(at):
                plays.add((player, at))
            if (player, row['chart']) in charts:
                letters.add((player, at, row['chart']))
        elif (week == window.week or type(at) is int and window.includes(at)
              or type(upper) is int and upper >= window.week
              and (type(lower) is not int or lower < window.week + WEEK)):
            uncertain.add(player)
    uncertain.difference_update(p for p, _ in plays)
    return tuple(plays), {p: len(weeks) for p, weeks in prior.items()}, len(uncertain), tuple(letters)


def read_qa(root, window):
    """Only local, quiescent synthetic fixtures created under this run's scratch directory."""
    if 'TAIKO_DA2_RUN_ID' in os.environ or 'TAIKO_DA2_MODE' in os.environ or not os.environ.get('QA_RUN_TMPDIR'):
        raise ValueError('Expected an isolated QA run')
    scratch = Path(os.environ['QA_RUN_TMPDIR']).resolve(strict=True)
    root = Path(root).resolve(strict=True)
    if not root.is_relative_to(scratch):
        raise ValueError('QA world must be inside this run')
    with _read(root / 'makina/growth.sqlite3', root) as conn:
        if (conn.execute('PRAGMA application_id').fetchone()[0] != APPLICATION_ID
                or conn.execute('PRAGMA user_version').fetchone()[0] != VERSION):
            raise ValueError('Expected a supported Makina ledger')
        folder = root / 'batches'
        scopes = _sqlite_scopes(root, folder) if folder.is_dir() and folder.resolve() == folder else None
        return summarize_world(conn, scopes, window)


def summarize_world(conn, scopes, window):
    """Run only inside a guarded, quiescent QA reader. Returns aggregates only."""
    created = dict(conn.execute('SELECT player,created_at FROM player WHERE created_at<?',
                                (window.week + WEEK,)))
    visits, held_requests = _visits(conn, window)
    letters = _letters(conn, visits, window)
    plays, prior, uncertain, letter_plays = _practices(
        conn, window, {(player, chart) for (player, _), items in (letters or {}).items() for _, chart in items})
    paid = _purchases(conn, window) if ready(conn, 'purchase') else None
    wear = ()
    if ready(conn, 'growth_memory'):
        wear = tuple(conn.execute("""
            SELECT player,occurred_at,item_id FROM growth_memory WHERE kind='equip' AND item_id<>''
            AND occurred_at>=? AND occurred_at<?""", (window.week, min(window.until, window.week + 3 * WEEK))))
    sheets, stats, held = _sheets(scopes, window, held_requests)
    if visits is not None:
        visits += held
    return report(Sample(visits, sheets, plays, paid, created, prior, uncertain, stats, wear,
                         letters, letter_plays), window)


def example():
    """Three invented accounts, a separately observed held sheet and two complete follow-up windows."""
    week = int(datetime(2026, 12, 21, tzinfo=SHANGHAI).timestamp())
    visits = (
        Visit('a', week + 5, 1, '主页', score_key='x', copy_id='hello'),
        Visit('a', week + DAY, 2, '回忆详情', 'practice', 'y'),
        Visit('a', week + 2 * DAY, 3, '回忆详情', 'practice', 'y'),
        Visit('a', week + 3 * DAY, 4, '装备', 'first_explorer', 'y'),
        Visit('a', week + 4 * WEEK, 5, '主页'),
        Visit('b', week + 6, 6, '推荐歌曲', kind='held_sheet'),
        Visit('c', week + 7, 7, '商店'),
        *(Visit('c', week + k * WEEK, 7 + k, '主页') for k in range(1, 13)),
    )
    sample = Sample(visits, (('a', week), ('a', week + 1)), (('a', week + 8), ('b', week + 9)),
                    (('a', week + DAY, 'first_explorer'),), {'c': week}, {'a': 1, 'b': 4})
    return report(sample, Window(week, week, week + 13 * WEEK))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--world', type=Path, help='closed synthetic World root inside QA_RUN_TMPDIR')
    for name in ('week', 'since', 'until'):
        parser.add_argument('--' + name, type=int, help='Unix seconds')
    args = parser.parse_args()
    dates = (args.week, args.since, args.until)
    if args.world is not None and None not in dates:
        try:
            result = read_qa(args.world, Window(*dates))
        except (OSError, sqlite3.Error, ValueError, OverflowError):
            parser.error('invalid QA world or observation window')
    elif args.world is None and dates == (None, None, None):
        result = example()
    else:
        parser.error('supply --world, --week, --since, --until together')
    print(json.dumps(dict(scope='synthetic_qa', **result), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
