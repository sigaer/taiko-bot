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
    incomplete: bool = False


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
    if not _supported(grant) or cursor(conn, grant) is not None or evidence.partial(grant):
        return
    state = dict(start=max(now, ANCHOR - 1), enrolled=now, first=grant.publication_id)
    # A different binding cannot inherit a play. Nor can it erase a
    # deletion or counter reset already witnessed on the same source.
    prior = (json.loads(row[0]) for row in conn.execute(
        "SELECT value FROM makina_setting WHERE player=? AND name LIKE ?", (grant.player_id, 'practice.anchor.%')))
    previous = max((p for p in prior if p['source'] == grant.source), key=lambda p: p['sequence'], default=None)
    if previous:
        floors = previous.get('floors', {})
        if previous.get('gap'):
            state['gap'] = previous['gap']
        # The latest binding might not have opened Makina after deletion.
        # Use that pointer for negative evidence only, never for settlement.
        if previous['publication'] != grant.publication_id:
            changes = _walk(grant, encode(previous))
            if changes.gap:
                state['gap'] = [previous['sequence'], grant.sequence]
            for before, after in changes.edges:
                _track(floors, _previous(before, floors), after)
        if floors:
            state['floors'] = floors
    _save(conn, grant, now, state)


def _index(snapshot):
    return {key: tuple(row.get(field) for field in CUMULATIVE)
            for row in snapshot.current['songs'] if (key := row_chart_id(row))}


def _diff(old, new, left, right):
    # Unavailable charts cannot earn anything. Their counter resets still
    # matter if they return to the catalog with a one-play total.
    charts = {chart for chart in left.keys() | right.keys()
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
    if not raw:
        return Changes(raw)
    return _walk(grant, raw)


def _walk(grant, raw):
    anchor = json.loads(raw)
    if anchor['publication'] == grant.publication_id:
        return Changes(raw)
    if anchor['sequence'] >= grant.sequence or anchor['source'] != grant.source:
        return Changes(raw, gap=True)
    # A partial delivery cannot replace a complete baseline. Leave the
    # cursor intact until there is another authoritative document.
    if evidence.partial(grant):
        return Changes(raw, incomplete=True)
    grant.verify_read()
    from .native import NativeReadError
    frames = []
    gap = False
    try:
        view, new, right = grant._view, grant, _index(grant)
        while view.manifest['sequence'] > anchor['sequence']:
            view = view.parent(max_metadata_bytes=MAX_RECEIPT_BYTES)
            if view is None or (view.manifest['sequence'] == anchor['sequence']
                                and view.manifest['commitId'] != anchor['publication']):
                gap = True
                break
            try:
                old = snapshot_for(grant, view)
            except (OSError, ValueError, KeyError, TypeError, PublicationError, NativeReadError):
                old = None
            if old is None:
                # A non-adjacent pair contributes only counter floors. Later
                # adjacent, verified pairs remain usable independently.
                gap = True
                continue
            left = _index(old)
            frames.append(_diff(old, new, left, right))
            new, right = old, left
    except (OSError, ValueError, KeyError, TypeError, PublicationError, NativeReadError):
        gap = True
    finally:
        grant.verify_read()
    return Changes(raw, tuple(pair for frame in reversed(frames) for pair in frame), gap=gap)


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


def untrusted_baselines(conn, grant, charts, baselines):
    """A new receipt cannot turn a known deletion into an unseen chart.

    Delivery may precede settlement, including a deferred ACK. Evaluate
    negative evidence only up to the receipt's own Publication. Do not
    advance the independent cursor or consume any of its plays here.
    """
    if not charts or not (raw := cursor(conn, grant)):
        return set()
    anchor = json.loads(raw)
    floors = anchor.get('floors', {})
    gap = anchor.get('gap')
    through = baselines[charts[0]]['sequence']
    if anchor['sequence'] < through:
        history = _walk(grant, raw)
        gap = gap or history.gap
        for previous, current in history.edges:
            if current['sequence'] > through:
                break
            _track(floors, _previous(previous, floors), current)
    return {key for key in charts
            if key in floors or (gap and baselines[key]['state'] == 'missing')}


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
    if changes.incomplete:
        return
    floors = state.setdefault('floors', {})
    if changes.gap:
        state['gap'] = [state['sequence'], grant.sequence]
    for previous, current in changes.edges:
        previous = _previous(previous, floors)
        _track(floors, previous, current)
        if (now < ANCHOR or previous['chart'] not in grant.eligible or previous['chart'] in grant.ambiguous_charts
                or current['state'] != 'present'
                or current.get('rawChart') != grant.raw_chart_ids.get(current['chart'])):
            continue
        if not evidence._child(previous, current):
            continue
        if previous['state'] == 'missing':
            if previous.get('counterFloor'):
                continue
            if state.get('gap'):
                previous = dict(previous, incompleteHistory=True)
        # The two receipts prove a Hiroba interval, even if the initial
        # scrape was just before the user first opened the page.
        start = state['start']
        if grant.source == 'hiroba' and previous['publication'] == state['first']:
            lower = evidence.source_time(previous.get('captureStart'))
            if lower:
                start = max(ANCHOR - 1, min(start, int(lower.timestamp()) - 1))
        consume(previous['chart'], start, previous, current)
    _save(conn, grant, now, state)
