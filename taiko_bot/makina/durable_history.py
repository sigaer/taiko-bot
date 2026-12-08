"""Read scoped source checkpoints with the same identity checks as live history."""
from types import SimpleNamespace
import json
import sqlite3

from taiko_store import practice_evidence
from taiko_bot.catalog_identity import load_identity_map


def physical_scope(grant, charts):
    aliases = load_identity_map(grant._songs / 'song_data.json')
    result = set()
    for chart in charts:
        _, song, _, course = chart.split(':')
        song = int(song)
        result.add(chart)
        result.update(f'song:{physical}:course:{course}' for physical, canonical in aliases.items() if canonical == song)
        raw = grant.raw_chart_ids.get(chart)
        if raw:
            result.add(raw)
    return result


def enroll(grant, charts):
    grant.verify()
    practice_evidence.enroll(grant._view.store, physical_scope(grant, charts), grant.sequence)
    grant.verify()


def read(series, grant, view, sequence, publication, charts):
    from .native import NativeReadError
    try:
        frames = practice_evidence.read(view.store, sequence, publication, grant.sequence-1, physical_scope(grant, charts))
        if frames is None:
            return None
        result = []
        previous = publication
        for manifest, current in frames:
            archived = SimpleNamespace(manifest=manifest, store=view.store,
                publication=dict(sequence=manifest['sequence'], commitId=manifest['commitId']),
                current_raw=lambda current=current: json.dumps(current).encode())
            captured = series._capture(grant, archived, charts, durable=True)
            if captured is None:
                return None
            result.append(captured)
            previous = manifest['commitId']
        if view.manifest.get('previousCommitId') != previous:
            return None
        result.append(series._capture(grant, view, charts, durable=True))
        return tuple(result) if all(item is not None for item in result) else None
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error, NativeReadError):
        return None
