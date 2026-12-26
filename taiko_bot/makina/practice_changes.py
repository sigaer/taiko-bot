"""A binding-scoped pointer into Publication, never a copy of the score book.

Walk only the new parent edges. Retain the two counter projections of *changed*
charts for the writer, not one row per possible chart. A collected ancestor,
a delta document or a different source cannot certify absence or a first play.
"""
from dataclasses import dataclass
import json

from taiko_bot.runtime.request_timing import measured
from . import evidence
from .ledger import encode
from .practice_cautions import Cautions, Recovered
from . import practice_shelf, practice_windows
from .release_calendar import ANCHOR


@dataclass(frozen=True)
class Changes:
    cursor: str | None
    live: practice_windows.Window = practice_windows.Window()
    recoveries: tuple[practice_windows.Window, ...] = ()
    incomplete: bool = False
    shelf: practice_shelf.Review = practice_shelf.Review()

    @property
    def gap(self):
        return self.live.gap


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
                 catalog=grant.catalog_revision, object=grant.score_object)
    conn.execute('INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,?,?,?) '
                 'ON CONFLICT(player,name) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                 (*_key(grant), encode(state), now))


def _checkpoint(state, grant, cautions):
    checkpoint = {k: state[k] for k in ('sequence', 'publication', 'object') if k in state}
    checkpoint['end'] = [grant.sequence, grant.publication_id, grant.score_object]
    cautions.save(checkpoint)
    return checkpoint


def enroll(conn, grant, now, *, recheck=False):
    if not _supported(grant) or evidence.partial(grant):
        return
    existing = cursor(conn, grant)
    if existing is not None:
        # A separate ACK may have established this exact pointer after
        # the page's read phase. Verify its pending ranges under the writer
        # before the older plan can settle or retire any of them.
        return prepare(grant, existing, now) if recheck else None
    state = dict(start=max(now, ANCHOR - 1), enrolled=now, first=grant.publication_id)
    # A different binding cannot inherit a play. Nor can it erase a
    # deletion or counter reset already witnessed on the same source.
    prior = (json.loads(row[0]) for row in conn.execute(
        "SELECT value FROM makina_setting WHERE player=? AND name LIKE ?", (grant.player_id, 'practice.anchor.%')))
    previous = max((p for p in prior if p['source'] == grant.source), key=lambda p: p['sequence'], default=None)
    recoveries = ()
    if previous:
        # A missing parent may return after rebinding. Keep its trusted
        # bounds solely to rule out a reset. The new binding owns neither
        # the previous practice start nor any plays in those intervals.
        prepared = _walk(grant, previous)
        cautions = Cautions(previous)
        cautions.save(state)
        if previous.get('gap'):
            state['gap'] = previous['gap']
        pending = _pending(previous)
        recoveries = prepared.recoveries
        # Hand even the last stretch before rebinding to the same writer.
        # An ACK-only transaction persists these pointers for settlement,
        # while a normal visit reuses the already-read windows immediately.
        if previous['sequence'] < grant.sequence:
            pending.append(_checkpoint(previous, grant, cautions))
            recoveries += (prepared.live,)
        elif previous['publication'] != grant.publication_id:
            state['gap'] = [previous['sequence'], grant.sequence]
        if pending:
            state['pending'] = [dict(item, negative_only=True) for item in pending]
    _save(conn, grant, now, state)
    if recoveries:
        return Changes(encode(state), recoveries=recoveries)


@measured('makina.practice_changes')
def prepare(grant, raw, now):
    """Prepare outside the growth writer. The writer checks the exact starting pointer again."""
    if not raw:
        return Changes(raw)
    return _walk(grant, json.loads(raw), raw)


def _pending(anchor):
    # Earlier candidate builds rotated failed reads to the back of the queue.
    # A later repair must not make a lower count appear valid before the
    # earlier reset is examined in the same transaction.
    return sorted(anchor.get('pending', ()), key=lambda item: item['sequence'])


def _walk(grant, anchor, raw=None):
    same = anchor['publication'] == grant.publication_id
    pending = _pending(anchor)
    if same and not pending and not anchor.get('shelf'):
        return Changes(raw)
    if anchor['sequence'] > grant.sequence or anchor['source'] != grant.source:
        return Changes(raw, practice_windows.Window(gap=True))
    if evidence.partial(grant):
        return Changes(raw, incomplete=True)
    grant.verify_read()
    try:
        live = practice_windows.Window() if same else practice_windows.read(grant, anchor)
        # All outstanding ranges can constrain this very publication, even
        # when one side has since changed bindings. No two ranges overlap.
        recoveries = tuple(practice_windows.read(grant, item, end=item['end']) for item in pending)
        # A dry walk for account change or recommendation enrollment only
        # needs negative evidence already maintained by the ordinary cursor.
        review = practice_shelf.prepare(grant, anchor) if raw else practice_shelf.Review()
        return Changes(raw, live, recoveries, shelf=review)
    finally:
        grant.verify_read()


def recovered_cautions(grant, changes):
    """Expose successful retries to goal settlement before either cursor advances.

    Reuse the prepared recovery and live edges. If the anchor has moved since
    the outage, read just the intervening range for affected courses, once.
    This view only constrains other receipts. It never authorizes a play.
    """
    if not changes or not changes.cursor or not (changes.recoveries or changes.live.edges):
        return None
    anchor = json.loads(changes.cursor)
    prior = Cautions({})
    bounds, edges, following, charts = [], [], [], set()
    resets = {}
    start = None

    def follow(pairs, *, live=False):
        for previous, current in pairs:
            chart = current['chart']
            if live and chart not in charts:
                # Another binding can have paid an endpoint while this
                # one was away. Its own full catch-up can now disprove the
                # endpoint, even though this binding never missed a page.
                before, after = previous['record'], current['record']
                if chart in prior.floors or any((before.get(k) or 0) > (after.get(k) or 0)
                                                for k in evidence.CUMULATIVE):
                    charts.add(chart)
            if chart in charts:
                following.append((prior.observe(previous, current, resets=resets), current))

    def between(end):
        if charts and start and start['sequence'] < end['sequence']:
            stop = [end[k] for k in ('sequence', 'publication', 'object')]
            follow(practice_windows.read(grant, start, end=stop, courses=charts).edges)

    for checkpoint, attempt in zip(_pending(anchor), changes.recoveries, strict=True):
        between(checkpoint)
        if attempt.retry:
            follow(attempt.edges)
        else:
            prior.merge(Cautions(checkpoint))
            edges.extend((prior.observe(previous, current, resets=resets), current)
                         for previous, current in attempt.edges)
            bounds.append((checkpoint, prior))
            charts.update(prior.floors, prior.conflicts)
            # Keep this checkpoint's own adverse evidence immutable. A
            # later endpoint may clear it only for observations that follow.
            prior = prior.copy()
        sequence, publication, obj = checkpoint['end']
        start = dict(sequence=sequence, publication=publication, object=obj)
    between(anchor)
    prior.merge(Cautions(anchor))
    follow(changes.live.edges, live=True)
    if not bounds and not following:
        return None
    return Recovered(tuple(bounds), tuple(edges), tuple(following),
                     (grant.player_id, grant.source, grant.binding_observation), resets)


class BaselineReview:
    """One verified walk for all ACKs recovered in this writer transaction.

    Each delivery still gets a separate replay up to its own Publication.
    Never rewind the practice cursor, consume a play, or apply a later reset
    to an earlier receipt. A different writer's anchor invalidates the plan.
    """

    def __init__(self, conn, grant, prepared=None):
        self.grant = grant
        self.raw = cursor(conn, grant)
        self.window = None
        if self.raw and prepared and self.raw == prepared.cursor:
            self.window = Changes(self.raw, prepared.live, prepared.recoveries, prepared.incomplete)

    def untrusted(self, charts, baselines):
        if not charts or not self.raw:
            return set()
        anchor = json.loads(self.raw)
        through = baselines[charts[0]]['sequence']
        changes = Changes(self.raw)
        if anchor['sequence'] < through or anchor.get('pending'):
            if self.window is None:
                self.window = _walk(self.grant, anchor)
            changes = self.window
        cautions, gap = _apply(self.grant, anchor, changes, None, through=through)
        for chart in charts:
            if cautions.disputed(baselines[chart]):
                baselines[chart] = dict(baselines[chart], scoreConflict=True)
        return {key for key in charts
                if cautions.blocks(baselines[key]) or (gap and baselines[key]['state'] == 'missing')}


@measured('makina.self_practice')
def settle(conn, grant, now, prepared, consume):
    if not _supported(grant):
        return
    raw = cursor(conn, grant)
    if not raw:
        enroll(conn, grant, now)
        return
    state = json.loads(raw)
    if state['publication'] == grant.publication_id and not state.get('pending') and not state.get('shelf'):
        return False
    changes = prepared if prepared and prepared.cursor == raw else prepare(grant, raw, now)
    if changes.incomplete:
        return bool(state.get('pending'))
    cautions, _ = _apply(grant, state, changes, now, consume=consume)
    cautions.save(state)
    _save(conn, grant, now, state)
    return bool(state.get('pending') or changes.shelf.retry)


def _apply(grant, state, changes, now, *, consume=None, through=None):
    cautions = Cautions(state)
    for window, earlier, endpoint in changes.shelf.windows:
        _observe(grant, state, now, window, earlier, consume, through, repair=endpoint)
    for chart in changes.shelf.resolved:
        del state['shelf'][chart]
    if not state.get('shelf'):
        state.pop('shelf', None)
    pending = _pending(state)
    state.pop('pending', None)
    if changes.recoveries:
        retries = zip(pending, changes.recoveries, strict=True)
        pending = []
        prior = Cautions({})
        for checkpoint, attempt in retries:
            prior.merge(Cautions(checkpoint))
            if attempt.retry:
                prior.save(checkpoint)
                pending.append(checkpoint)
                # A missing middle page still leaves two attested endpoints.
                # Their drop constrains today's enrollment immediately.
                # It cannot grant an attempt, even on a new binding.
                _observe(grant, state, now, attempt, prior, None, through, repair=False)
                cautions.merge(prior)
                continue
            if attempt.gap:
                state['gap'] = [checkpoint['sequence'], checkpoint['end'][0]]
            accepted = None if checkpoint.get('negative_only') else consume
            _observe(grant, state, now, attempt, prior, accepted, through, repair=checkpoint['end'][1])
            if checkpoint['end'][0] == state['sequence']:
                cautions = prior
            else:
                cautions.merge(prior)
    if changes.live.retry:
        pending.append(_checkpoint(state, grant, cautions))
    elif changes.gap:
        state['gap'] = [state['sequence'], grant.sequence]
    if pending:
        state['pending'] = pending
    _observe(grant, state, now, changes.live, cautions, consume, through, repair=False)
    return cautions, bool(state.get('gap') or pending)


def _observe(grant, state, now, window, cautions, consume, through, *, repair):
    for previous, current in window.edges:
        if through is not None and current['sequence'] > through:
            break
        chart = current['chart']
        conflict = cautions.conflicts.get(chart)
        previous = cautions.observe(previous, current)
        if consume is None or now < ANCHOR or current['state'] != 'present' or not current.get('rawChart'):
            continue
        if not evidence._child(previous, current):
            continue
        if chart in grant.uncertain_charts:
            practice_shelf.hold(state, previous, current, conflict)
            continue
        if not evidence.available_chart(grant, current, archive=True):
            continue
        if previous['state'] == 'missing':
            if previous.get('counterFloor'):
                continue
            if state.get('gap') or state.get('pending') or state.get('shelf', {}).get(chart, {}).get('incomplete'):
                previous = dict(previous, incompleteHistory=True)
        # The two receipts prove a Hiroba interval, even if the initial
        # scrape was just before the user first opened the page.
        start = state['start']
        if grant.source == 'hiroba' and previous['publication'] == state['first']:
            lower = evidence.source_time(previous.get('captureStart'))
            if lower:
                start = max(ANCHOR - 1, min(start, int(lower.timestamp()) - 1))
        consume(previous['chart'], start, previous, current, repair=repair)
