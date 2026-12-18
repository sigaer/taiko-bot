"""Selection-time material identity. Held-sheet reads never consult the policy."""
import os
from pathlib import Path

from .acceptance import digest
from .display_capacity import VERSION as DISPLAY_VERSION
from .foundation_course import VERSION as FOUNDATION_VERSION
from .bot import PUBLIC_FILES
from .intensity_material import VERSION as INTENSITY_VERSION
from .inputs import player_inputs, read, stamp
from .public_materials import content_revision
from .specialist_direction import VERSION as DIRECTION_VERSION

LEGACY = '0.40.1'
R3 = 'r3-v1'
PB_MODEL = 'pb-r3.3'


def selected():
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        from da2.control import recommendation
        return recommendation()[0]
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
    paths = [songs / name for name in (*PUBLIC_FILES, 'song_score.json', 'taiko_goku_all_levels_stream.json')]
    paths.extend((root / 'catalog-material.jsonl.gz', root / 'inputs/catalog.json',
                  root / 'inputs' / ('player-' + digest(player) + '.json')))
    for mapping, keys in ((config, ('structureIndex', 'rhythm')),
                          (descriptor, ('cohort', 'acceptedPortfolio', 'scoreSeed'))):
        paths.extend(Path(mapping[key]) for key in keys if mapping.get(key))

    def revision(path):
        try:
            return content_revision(path, stamp(path))
        except FileNotFoundError:
            return None
    return digest([R3, __version__, ROLL_SPEED_IPS, facts_version, PB_MODEL, INTENSITY_VERSION, DISPLAY_VERSION, FOUNDATION_VERSION, DIRECTION_VERSION,
                   [(str(path), revision(path)) for path in paths]])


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
