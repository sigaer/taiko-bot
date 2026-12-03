"""Recover the exact first Makina Publication through its live native lease."""
import re
from time import monotonic

from taiko_store.publication import PublicationError
from .legacy_snapshot import from_view

MAX_PUBLICATIONS = 256
MAX_METADATA_BYTES = 8 * 1024**2
MAX_TOTAL_METADATA_BYTES = 64 * 1024**2
MAX_SCORE_BYTES = 64 * 1024**2
MAX_SECONDS = 5


def recover(grant, first_publication):
    """Return aggregate-only first snapshot, or None when history cannot be proven.

    The anchor is the immutable ``player.first_publication`` reference, never
    supplied by a QQ command. Missing ancestry, collected objects, changed
    catalog identity, and ambiguous old rows all safely choose R1.3 adoption.
    Authorization revocation is *not* swallowed as historical unavailability.
    """
    from .native import NativeReadError

    grant.verify()
    try:
        if not isinstance(first_publication, dict):
            return None
        first = first_publication
        sequence = first.get('sequence')
        if (type(sequence) is not int or not 0 <= grant.sequence - sequence <= MAX_PUBLICATIONS
                or not re.fullmatch('[a-f0-9]{32}', str(first.get('id', '')))
                or not re.fullmatch('[a-f0-9]{64}', str(first.get('fingerprint', '')))
                or first.get('catalog') != grant.catalog_revision
                or first.get('source') != grant.source
                or first.get('lineage') not in (list(grant.lineage), grant.lineage,
                                               [grant.lineage[0], grant.lineage[1], list(grant.lineage[2])])
                or grant.lineage != (grant.source, grant.player_id, ())
                or grant.source not in ('wahlap', 'hiroba')):
            return None
        deadline = monotonic() + MAX_SECONDS
        view = grant._view
        metadata_bytes = 0
        while view.manifest['sequence'] > sequence:
            if monotonic() >= deadline:
                return None
            view = view.parent(max_metadata_bytes=MAX_METADATA_BYTES)
            if view is None or 'dependencyHash' in view.manifest:
                return None
            # Count the actual in-memory receipt representation, retaining
            # only one ancestor view at a time under the same shared lease.
            import json
            metadata_bytes += len(json.dumps(view.manifest, ensure_ascii=False).encode())
            if metadata_bytes > MAX_TOTAL_METADATA_BYTES:
                return None
        if (view.publication != dict(commitId=first['id'], sequence=sequence)
                or view.manifest['files'].get('current', {}).get('bytes', MAX_SCORE_BYTES + 1) > MAX_SCORE_BYTES):
            return None
        result = from_view(grant, view)
        if (result['fingerprint'] != first['fingerprint']
                or result['issues'].get('duplicate_charts') or result['issues'].get('invalid_identity')
                or monotonic() >= deadline):
            return None
        return result
    except (OSError, ValueError, TypeError, KeyError, PublicationError, NativeReadError):
        return None
    finally:
        grant.verify()
