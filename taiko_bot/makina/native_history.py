"""Bounded receipt walk under one live native grant, retaining only chart projections."""
from copy import deepcopy
import re
from time import monotonic
from types import SimpleNamespace

from taiko_store.publication import PublicationError
from .evidence import capture_many
from .native_rows import ChartRows

MAX_PUBLICATIONS = 32
MAX_CHARTS = 1024  # bounded chart projections, including long-running accounts
MAX_SCORE_BYTES = 64 * 1024**2
MAX_RECEIPT_BYTES = 8 * 1024**2
MAX_SECONDS = 5


def snapshot_for(grant, view):
    """One verified full source document under the current native lease."""
    from .native import NativeReadError, _chart_proofs, _decoder_aliases, _lineage, _scores

    publication = view.publication
    if publication['commitId'] == grant.publication_id:
        return grant
    manifest = view.manifest
    if manifest.get('partialCurrent') or 'dependencyHash' in manifest or 'current' not in manifest['files']:
        return None
    aliases = _decoder_aliases(view.store.root, grant._songs)
    current, duplicates, raw_chart_ids, _ = _scores(view, aliases)
    try:
        if (_lineage(current, grant) != grant.lineage or (current.get('_meta') or {}).get('full') is False
                or current.get('songs_removed')):
            return None
    except NativeReadError:
        return None
    proofs = _chart_proofs(grant._makina_root, grant.player_id, grant.lineage, view, current, raw_chart_ids)
    rows = ChartRows(current)
    return SimpleNamespace(current=current, chart_rows=rows, chart_input=rows.select,
        ambiguous_charts=duplicates, raw_chart_ids=raw_chart_ids,
        chart_proofs=proofs, score_object=manifest['files']['current']['sha256'],
        player_id=grant.player_id, source=grant.source, binding_observation=grant.binding_observation,
        catalog_revision=grant.catalog_revision, publication_id=publication['commitId'],
        sequence=publication['sequence'], previous_publication_id=manifest.get('previousCommitId'))


class EvidenceSeries:
    def __init__(self):
        self.captures = {}
        self.score_bytes = 0
        self.deadline = None

    def _capture(self, grant, view, charts, *, durable=False):
        publication = view.publication
        cached = self.captures.setdefault(publication["commitId"], {})
        missing = charts - cached.keys()
        if missing:
            if not durable and len(cached) + len(missing) > MAX_CHARTS:
                return None
            if publication["commitId"] != grant.publication_id:
                self.score_bytes += view.manifest["files"]["current"]["bytes"]
                if not durable and self.score_bytes > MAX_SCORE_BYTES:
                    return None
            snapshot = snapshot_for(grant, view)
            if snapshot is None:
                return None
            cached.update(capture_many(snapshot, missing))
        return {chart: deepcopy(cached[chart]) for chart in charts}

    def read(self, grant, view, anchor_seq, anchor_pub, charts):
        charts = frozenset(charts)
        if type(anchor_seq) is not int or anchor_seq < 0 or not isinstance(anchor_pub, str) or not re.fullmatch(r"[a-f0-9]{32}", anchor_pub):
            return None
        if anchor_seq < grant.sequence and charts:
            from .durable_history import read
            durable = read(self, grant, view, anchor_seq, anchor_pub, charts)
            if durable is not None:
                return durable
            if grant.sequence - anchor_seq > MAX_PUBLICATIONS or len(charts) > MAX_CHARTS:
                from . import retained_history
                return retained_history.read(grant, view, anchor_seq, anchor_pub, charts)
        return self._live(grant, view, anchor_seq, anchor_pub, charts)

    def _live(self, grant, view, anchor_seq, anchor_pub, charts):
        from .native import NativeReadError

        if (type(anchor_seq) is not int or anchor_seq < 0 or not isinstance(anchor_pub, str)
                or not re.fullmatch(r"[a-f0-9]{32}", anchor_pub)):
            return None
        charts = frozenset(charts)
        distance = grant.sequence - anchor_seq
        if not (0 <= distance <= MAX_PUBLICATIONS and 0 < len(charts) <= MAX_CHARTS):
            return None
        if distance == 0:
            return () if anchor_pub == grant.publication_id else None
        if self.deadline is None:
            self.deadline = monotonic() + MAX_SECONDS
        result = []
        # Read one bounded, validated receipt/object at a time. The anchor is
        # the caller's previously verified receipt; its own raw bytes need
        # not survive collection if the first child's pointer still proves it.
        try:
            for index in range(distance):
                if monotonic() >= self.deadline:
                    return None
                if index:
                    view = view.parent(max_metadata_bytes=MAX_RECEIPT_BYTES)
                    if view is None:
                        return None
                captures = self._capture(grant, view, charts)
                if captures is None or monotonic() >= self.deadline:
                    return None
                result.append(captures)
            if view.manifest.get("previousCommitId") != anchor_pub:
                return None
        except (OSError, ValueError, TypeError, KeyError, PublicationError, NativeReadError):
            return None
        return tuple(reversed(result))
