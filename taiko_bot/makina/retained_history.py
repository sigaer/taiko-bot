"""Replay a backlog of still-present Publications, one source object at a time.

The live archive's normal retention limit is not evidence of a gap. A long
walk keeps only goal fields and the verified clock and parent for each step.
It never stores another score document or invents a missing edge.
"""
from collections.abc import Mapping

from taiko_store.publication import PublicationError
from . import evidence


_HEADER = ('publication', 'sequence', 'parent', 'scoreObject', 'fingerprint', 'syncedAt')


class _Frame(Mapping):
    """Share unchanged per-chart counters. Hand callers private observations."""

    def __init__(self, snapshot, charts, previous, batch):
        self.rows = previous
        self.header = None
        for left in range(0, len(charts), batch):
            for chart, item in evidence.capture_many(snapshot, charts[left:left + batch]).items():
                if self.header is None:
                    self.header = {field: item[field] for field in _HEADER}
                for field in _HEADER:
                    del item[field]
                if item != previous.get(chart):
                    if self.rows is previous:
                        self.rows = previous.copy()
                    self.rows[chart] = item

    def __getitem__(self, chart):
        row = self.rows[chart]
        result = dict(row, **self.header, record=row['record'].copy(), topology=list(row['topology']))
        if 'verifiedCounters' in result:
            result['verifiedCounters'] = list(result['verifiedCounters'])
        return result

    def __len__(self):
        return len(self.rows)

    def __iter__(self):
        return iter(self.rows)


def read(grant, view, sequence, publication, charts):
    from .native import NativeReadError
    from .native_history import MAX_CHARTS, MAX_RECEIPT_BYTES, MAX_SCORE_BYTES, snapshot_for

    charts = tuple(charts)
    frames = []
    try:
        while view.manifest['sequence'] > sequence:
            if view.manifest['files']['current']['bytes'] > MAX_SCORE_BYTES:
                return None
            snapshot = snapshot_for(grant, view)
            if snapshot is None or evidence.partial(snapshot):
                return None
            frames.append(_Frame(snapshot, charts, frames[-1].rows if frames else {}, MAX_CHARTS))
            del snapshot
            if view.manifest['sequence'] == sequence + 1:
                if view.manifest.get('previousCommitId') != publication:
                    return None
                return tuple(reversed(frames))
            view = view.parent(max_metadata_bytes=MAX_RECEIPT_BYTES)
            if view is None:
                return None
    except (OSError, ValueError, TypeError, KeyError, PublicationError, NativeReadError):
        return None
