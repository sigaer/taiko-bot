"""Selection-time material identity. Held-sheet reads never consult the policy."""
from functools import lru_cache
import gzip
from hashlib import sha256
import os
from pathlib import Path
import zlib

from .acceptance import digest
from .display_capacity import VERSION as DISPLAY_VERSION
from .foundation_course import VERSION as FOUNDATION_VERSION
from .bot import PUBLIC_FILES
from .inputs import player_inputs, read, stamp

LEGACY = '0.40.1'
R3 = 'r3-v1'
PB_MODEL = 'pb-r3.2'


def selected():
    policy = os.environ.get('TAIKO_RECOMMENDATION_POLICY', LEGACY)
    if policy not in (LEGACY, R3):
        raise ValueError('unknown recommendation policy')
    return policy


def material_key(root, player, songs):
    """Content revisions cover the mutable inputs of the isolated worker."""
    from sakura_taiko_core import __version__
    from taiko_bot.recommendation_pilot.scoring_r18 import ROLL_SPEED_IPS
    from .r3_facts import VERSION as facts_version

    root, songs = Path(root), Path(songs)
    config = read(root / 'inputs/catalog.json')
    descriptor = player_inputs(root, player)
    paths = [songs / name for name in PUBLIC_FILES]
    paths.extend((root / 'catalog-material.jsonl.gz', root / 'inputs/catalog.json',
                  root / 'inputs' / ('player-' + digest(player) + '.json')))
    for mapping, keys in ((config, ('structureIndex', 'rhythm')),
                          (descriptor, ('cohort', 'acceptedPortfolio'))):
        paths.extend(Path(mapping[key]) for key in keys if mapping.get(key))

    def revision(path):
        try:
            return content_revision(path, stamp(path))
        except FileNotFoundError:
            return None
    return digest([R3, __version__, ROLL_SPEED_IPS, facts_version, PB_MODEL, DISPLAY_VERSION, FOUNDATION_VERSION,
                   [(str(path), revision(path)) for path in paths]])


@lru_cache(maxsize=64)
def content_revision(path, file_stamp):
    """What the worker reads, hashed once per file version.

    The daily catalog jobs rewrite these files even when nothing changed, which
    gives them a new inode and mtime. Keying on content keeps the frozen pool, so
    a rewrite alone no longer forces every player through a cold rebuild.
    Gzip headers carry a write time, so compressed inputs hash their payload.
    """
    hasher = sha256()
    try:
        with (gzip.open if path.suffix == '.gz' else open)(path, 'rb') as stream:
            for block in iter(lambda: stream.read(1 << 20), b''):
                hasher.update(block)
    except FileNotFoundError:
        raise
    except (OSError, EOFError, zlib.error):
        # An unreadable file keeps the old behaviour: any rewrite changes the key.
        return ['unreadable', list(file_stamp)]
    return 'sha256:' + hasher.hexdigest()


def current_evidence(pool, selected_at):
    from datetime import datetime
    selected_at = datetime.fromisoformat(selected_at)
    current, deadlines = [], []
    for action in pool:
        details = action['evidence'].get('details') or {}
        if action['evidence'].get('b4') and not details.get('b4ValidUntil'):
            continue
        try:
            validity = [datetime.fromisoformat(details[key]) for key in ('evidenceValidUntil', 'b4ValidUntil')
                        if details.get(key)]
            if any(expiry.utcoffset() is None for expiry in validity):
                continue
        except (ValueError, TypeError):
            continue
        if not validity or min(validity) >= selected_at:
            current.append(action)
            deadlines.extend(validity)
    return current, min(deadlines).isoformat() if deadlines else None
