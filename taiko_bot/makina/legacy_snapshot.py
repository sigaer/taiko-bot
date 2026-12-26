"""Aggregate-only Legacy snapshots inside an existing verified native read lease."""
import json

from taiko_bot.portfolio.inputs import read
from taiko_bot.runtime.request_timing import measured
from .legacy_metrics import METRICS, summarize
from .legacy_catalog import RULE_VERSION


def from_view(grant, view):
    """The caller owns authorization and the live lease for this managed view."""
    from .native import NativeReadError, _decoder_aliases, _lineage, _scores

    if 'dependencyHash' in view.manifest:
        raise NativeReadError('merged')
    aliases = _decoder_aliases(view.store.root, grant._songs)
    if view is grant._view:
        # Already verified by the live grant. Read raw bytes only when
        # canonical chart IDs would hide a collision from Legacy.
        current, duplicates, fingerprint = grant.current, grant.ambiguous_charts, grant.fingerprint
        raw = json.loads(view.current_raw()) if grant._normalized else current
    else:
        from taiko_bot.portfolio.acceptance import digest
        current, duplicates, _, raw = _scores(view, aliases)
        fingerprint = digest(current)
    lineage = _lineage(current, grant)
    if lineage != grant.lineage:
        raise NativeReadError('changed')
    catalog = read(grant._songs / 'song_data.json')
    # Do not filter by CN shelf: a removed song may still have a real record.
    known_songs = {int(row['id']) for row in catalog}
    # Raw rows preserve malformed identities and duplicate alias collisions
    # which the ordinary canonical projection intentionally resolves.
    summary = summarize(raw, known_songs, aliases=aliases, ambiguous_charts=duplicates)
    identified = lineage == (grant.source, grant.player_id, ())
    if not identified:
        # The grant authenticates the chosen account, but a legacy source
        # object without matching embedded ownership cannot certify that
        # its records actually belong to that account.
        summary['metrics'] = dict.fromkeys(METRICS, None)
        summary['coverage'] = dict.fromkeys(METRICS, 'unavailable')
        summary['courses'] = dict.fromkeys(map(str, range(1, 6)), 0)
        summary['issues']['unverified_identity'] = 1
    publication = view.publication
    return dict(publication=publication['commitId'], sequence=publication['sequence'],
                fingerprint=fingerprint, source=grant.source, lineage=lineage,
                catalog_revision=grant.catalog_revision, rule_version=RULE_VERSION,
                observed_courses=tuple(sorted(key for key, value in summary['courses'].items() if value > 0)),
                authoritative=identified and grant.source in ('wahlap', 'hiroba'), **summary)


@measured('makina.legacy_snapshot')
def snapshot(grant):
    grant.verify()
    try:
        return from_view(grant, grant._view)
    finally:
        grant.verify()
