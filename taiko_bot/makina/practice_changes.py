"""A binding-scoped pointer into Publication, never a copy of the score book.

Walk only the new parent edges. Retain the two counter projections of *changed*
charts for the writer, not one row per possible chart. A collected ancestor,
a delta document or a different source cannot certify absence or a first play.
"""
from dataclasses import dataclass
import json

from taiko_bot.portfolio.outcomes import CUMULATIVE, row_chart_id
from taiko_bot.runtime.request_timing import count, measured
from taiko_store.publication import PublicationError
from . import evidence
from .ledger import encode
from .native_history import MAX_RECEIPT_BYTES, snapshot_for
from .release_calendar import ANCHOR


@dataclass(frozen=True)
class Changes:
    cursor: str | None
    edges: tuple = ()
    gap: bool = False


def _key(grant):
    # A second authorized platform can establish a starting point without
    # consuming the first one's pending publications. Rewards remain per player.
    return (grant.player_id, 'practice.anchor.' + grant.binding_observation)


def cursor(conn, grant):
    if not _supported(grant):
        return None
    row = conn.execute('SELECT value FROM makina_setting WHERE player=? AND name=?', _key(grant)).fetchone()
    return row[0] if row else None


def _supported(grant):
    return (getattr(grant, '_view', None) is not None and grant.source in ('wahlap', 'hiroba')
            and grant.lineage == (grant.source, grant.player_id, ()))


def _save(conn, grant, now, state):
    state.update(sequence=grant.sequence, publication=grant.publication_id, source=grant.source,
                 catalog=grant.catalog_revision)
    conn.execute('INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,?,?,?) '
                 'ON CONFLICT(player,name) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                 (*_key(grant), encode(state), now))


def enroll(conn, grant, now):
    if _supported(grant) and cursor(conn, grant) is None:
        _save(conn, grant, now, dict(start=max(now, ANCHOR - 1), enrolled=now, first=grant.publication_id))


def _index(snapshot):
    meta = snapshot.current.get('_meta') or {}
    if meta.get('full') is False or snapshot.current.get('songs_removed'):
        raise ValueError('partial observation')
    return {key: tuple(row.get(field) for field in CUMULATIVE)
            for row in snapshot.current['songs'] if (key := row_chart_id(row))}


def _diff(grant, old, new, left, right):
    charts = {chart for chart in (left.keys() | right.keys()) & grant.eligible
              if left.get(chart) != right.get(chart)
              or chart in old.ambiguous_charts or chart in new.ambiguous_charts
              or old.raw_chart_ids.get(chart) != new.raw_chart_ids.get(chart)}
    if not charts:
        return ()
    previous, current = (evidence.capture_many(snapshot, charts) for snapshot in (old, new))
    count('practice_changed_charts', len(charts))
    return tuple((previous[key], current[key]) for key in sorted(charts))


@measured('makina.practice_changes')
def prepare(grant, raw, now):
    """Prepare outside the growth writer. The writer checks the exact starting pointer again."""
    if not raw or now < ANCHOR:
        return Changes(raw)
    anchor = json.loads(raw)
    if anchor['publication'] == grant.publication_id:
        return Changes(raw)
    if anchor['sequence'] >= grant.sequence or anchor['source'] != grant.source:
        return Changes(raw, gap=True)
    grant.verify_read()
    from .native import NativeReadError
    try:
        frames = []
        view, new, right = grant._view, grant, _index(grant)
        while view.manifest['sequence'] > anchor['sequence']:
            view = view.parent(max_metadata_bytes=MAX_RECEIPT_BYTES)
            if view is None:
                return Changes(raw, gap=True)
            old = snapshot_for(grant, view)
            if old is None:
                return Changes(raw, gap=True)
            left = _index(old)
            frames.append(_diff(grant, old, new, left, right))
            new, right = old, left
        if view.manifest['commitId'] != anchor['publication']:
            return Changes(raw, gap=True)
        return Changes(raw, tuple(pair for frame in reversed(frames) for pair in frame))
    except (OSError, ValueError, KeyError, TypeError, PublicationError, NativeReadError):
        return Changes(raw, gap=True)
    finally:
        grant.verify_read()


def _previous(previous, floors):
    """An actual reset/deletion is exceptional. Carry only its outstanding high water."""
    if floor := floors.get(previous['chart']):
        previous = dict(previous, counterFloor=floor)
    if previous['source'] == 'hiroba' and evidence._complete_counters(previous):
        start, captured, end = (evidence.source_time(previous.get(key))
                                for key in ('captureStart', 'lastPlayAt', 'syncedAt'))
        if start and captured and end and start <= captured <= end:
            previous = dict(previous, freshChartSnapshot=True)
    return previous


def _track(floors, previous, current):
    chart = previous['chart']
    advanced = evidence.advance(previous, current)
    floor = advanced.get('counterFloor', {})
    if previous.get('state') == 'ambiguous' or current.get('state') == 'ambiguous':
        # Never infer a debut across an ambiguous or removed record.
        floor = dict(floor, stage_cnt=max(1, floor.get('stage_cnt', 0)))
    if any(current['record'].get(k) is None or current['record'][k] < v for k, v in floor.items()):
        floors[chart] = floor
    else:
        floors.pop(chart, None)


@measured('makina.self_practice')
def settle(conn, grant, now, prepared, consume):
    if not _supported(grant):
        return
    raw = cursor(conn, grant)
    if not raw:
        enroll(conn, grant, now)
        return
    state = json.loads(raw)
    if state['publication'] == grant.publication_id:
        return
    changes = prepared if prepared and prepared.cursor == raw else prepare(grant, raw, now)
    floors = state.setdefault('floors', {})
    if changes.gap:
        state.update(gap=[state['sequence'], grant.sequence], start=now, first=grant.publication_id)
    for previous, current in changes.edges:
        previous = _previous(previous, floors)
        _track(floors, previous, current)
        if (previous['chart'] in grant.ambiguous_charts or current['state'] != 'present'
                or current.get('rawChart') != grant.raw_chart_ids.get(current['chart'])):
            continue
        if previous.get('counterFloor') and previous['state'] == 'missing':
            continue
        # The two receipts prove a Hiroba interval, even if the initial
        # scrape was just before the user first opened the page.
        start = state['start']
        if grant.source == 'hiroba' and previous['publication'] == state['first']:
            lower = evidence.source_time(previous.get('captureStart'))
            if lower:
                start = max(ANCHOR - 1, min(start, int(lower.timestamp()) - 1))
        consume(previous['chart'], start, previous, current)
    _save(conn, grant, now, state)
