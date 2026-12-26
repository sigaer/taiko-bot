"""Read only a bounded range of authoritative parent edges under a live grant."""
from dataclasses import dataclass

from taiko_bot.runtime.request_timing import count
from taiko_store.publication import PublicationError
from . import evidence
from .native_history import MAX_RECEIPT_BYTES, snapshot_for


@dataclass(frozen=True)
class Window:
    edges: tuple = ()
    gap: bool = False
    retry: bool = False


def _diff(old, new, left, right, courses=None):
    # Unavailable charts cannot earn anything. Their counter resets still
    # matter if they return to the catalog with a one-play total.
    keys = left.keys() | right.keys() if courses is None else courses
    charts = {chart for chart in keys
              if left.get(chart) != right.get(chart)
              or chart in old.ambiguous_charts or chart in new.ambiguous_charts
              or old.raw_chart_ids.get(chart) != new.raw_chart_ids.get(chart)}
    if not charts:
        return ()
    previous, current = (evidence.capture_many(snapshot, charts) for snapshot in (old, new))
    count('practice_changed_charts', len(charts))
    return tuple((previous[key], current[key]) for key in sorted(charts))


def _pinned(grant, endpoint):
    if endpoint[1] == grant.publication_id:
        if list(endpoint) != [grant.sequence, grant.publication_id, grant.score_object]:
            raise PublicationError("Changed practice endpoint")
        return grant._view, grant
    view = grant._view.checkpoint(*endpoint, max_metadata_bytes=MAX_RECEIPT_BYTES)
    return view, snapshot_for(grant, view)


def read(grant, anchor, *, end=None, courses=None):
    """Walk back from a live or previously attested endpoint, stopping at the saved pointer.

    A missing receipt/object may return. A known partial or foreign source
    publication is permanently unsuitable and cannot become an adjacent edge.
    """
    from .native import NativeReadError
    failures = (OSError, ValueError, KeyError, TypeError, PublicationError, NativeReadError)
    frames = []
    gap = retry = False
    new = right = None
    try:
        view, new = _pinned(grant, end) if end else (grant._view, grant)
        if new is None or anchor['sequence'] >= new.sequence:
            return Window(gap=True)
        right = new.chart_rows.counters()
        while view.manifest['sequence'] > anchor['sequence']:
            view = view.parent(max_metadata_bytes=MAX_RECEIPT_BYTES)
            if view is None or (view.manifest['sequence'] == anchor['sequence']
                                and view.manifest['commitId'] != anchor['publication']):
                gap = True
                break
            try:
                old = snapshot_for(grant, view)
            except failures:
                retry = True
                old = None
            if old is None:
                gap = True
                continue
            left = old.chart_rows.counters()
            frames.append(_diff(old, new, left, right, courses))
            new, right = old, left
    except failures:
        gap = retry = True
    if retry and anchor.get('object') and new and right is not None and new.sequence > anchor['sequence']:
        # A missing intermediate manifest may also hide a counter reset.
        # The saved lower observation supplies negative evidence only.
        try:
            _, old = _pinned(grant, (anchor['sequence'], anchor['publication'], anchor['object']))
            if old is not None and old.sequence + 1 != new.sequence:
                frames.append(_diff(old, new, old.chart_rows.counters(), right, courses))
        except failures:
            pass
    return Window(tuple(pair for frame in reversed(frames) for pair in frame), gap, retry)
