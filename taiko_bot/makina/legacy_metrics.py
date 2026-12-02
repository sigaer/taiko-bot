"""Pure positive-evidence collection counts; no play events or reward semantics."""
from collections import Counter

from taiko_bot.catalog_identity import canonical_song_id
from taiko_bot.portfolio.crown import FIELDS, _count
from taiko_bot.portfolio.outcomes import SCORE_FIELDS

METRICS = ('charts', 'songs', 'clear', 'fc', 'df')
_CROWNS = tuple(FIELDS.values())
_ICONS = {'played': 0, 'silver': 1, 'gold': 2, 'dondaful': 3, 'donderfull': 3}


def summarize(current, known_songs, *, aliases=None, ambiguous_charts=(), completeness=()):
    """Aggregate verified raw Publication rows against the authoritative song catalog.

    ``completeness`` is an explicit *caller-verified* metric-scope attestation,
    not a field read from the score payload. No existing native source provides
    that attestation, so production callers leave it empty. An explicit attestation
    still cannot mask missing fields, unknown identities, or conflicting rows.
    """
    counts = dict.fromkeys(METRICS, 0)
    issues = Counter()
    courses = dict.fromkeys(map(str, range(1, 6)), 0)
    missing = dict.fromkeys(METRICS, False)
    rows = current.get('songs') if isinstance(current, dict) else None
    meta = current.get('_meta') or {} if isinstance(current, dict) else {}
    source = meta.get('source') if isinstance(meta, dict) else None
    if not isinstance(rows, list):
        return dict(metrics={key: None for key in METRICS},
                    coverage=dict.fromkeys(METRICS, 'unavailable'),
                    issues={'missing_rows': 1}, courses=courses)
    known_songs = frozenset(known_songs)
    indexed = {}
    duplicates = set(ambiguous_charts)
    for row in rows:
        if not isinstance(row, dict):
            issues['invalid_identity'] += 1
            continue
        physical = _count(row, 'song_no' if 'song_no' in row else 'song_id')
        course = _count(row, 'level')
        song = canonical_song_id(physical, aliases or {})
        if not physical or song not in known_songs or course not in range(1, 6):
            issues['invalid_identity'] += 1
            continue
        chart = f'song:{song}:course:{course}'
        if chart in indexed:
            duplicates.add(chart)
        indexed[chart] = (song, course, row)
    issues['duplicate_charts'] = len(duplicates)
    songs = set()
    for chart, (song, course, row) in indexed.items():
        if chart in duplicates:
            continue
        values = {key: _count(row, key) for key in SCORE_FIELDS}
        invalid = {key for key in SCORE_FIELDS if key in row and values[key] is None}
        stage = values['stage_cnt']
        rank = values['best_score_rank']
        if rank is not None and rank > 8:
            invalid.add('best_score_rank')
            values['best_score_rank'] = None
        # A positive score, play counter, judgement, or crown establishes a
        # record. A catalog placeholder and all-zero source defaults do not.
        positive = any(value is not None and value > 0 for value in values.values())
        contradictory = (source == 'wahlap' and stage == 0 and positive)
        if contradictory:
            issues['inconsistent_record'] += 1
            missing = dict.fromkeys(METRICS, True)
            continue
        if not positive:
            issues['unconfirmed_record'] += 1
            # Explicit all-zero native counters can prove an unplayed row,
            # but never establish that omitted charts were also unplayed.
            explicit_zero = (source == 'wahlap' and all(value == 0 for value in values.values()))
            if not explicit_zero:
                missing = dict.fromkeys(METRICS, True)
            continue
        counts['charts'] += 1
        courses[str(course)] += 1
        songs.add(song)
        if invalid:
            issues['invalid_fields'] += 1
            missing['charts'] = missing['songs'] = True
        crowns = [values[key] for key in _CROWNS]
        contradictory_crown = any(value is not None and stage is not None and value > stage
                                  for value in crowns)
        if contradictory_crown:
            issues['inconsistent_crowns'] += 1
        highest = max((index for index, value in enumerate(crowns, 1) if value is not None and value > 0), default=0)
        icon_matches = source != 'hiroba' or _ICONS.get(row.get('_hiroba_crown')) == highest
        if not icon_matches:
            issues['unconfirmed_source_crown'] += 1
        for index, key in enumerate(('clear', 'fc', 'df')):
            relevant = crowns[index:]
            if contradictory_crown or not icon_matches:
                missing[key] = True
                continue
            if any(value is not None and value > 0 for value in relevant):
                counts[key] += 1
            elif any(value is None for value in relevant):
                missing[key] = True
    counts['songs'] = len(songs)
    identity_issue = bool(issues['invalid_identity'] or duplicates)
    coverage = {}
    for key in METRICS:
        if key in completeness and source == 'wahlap' and not identity_issue and not missing[key]:
            coverage[key] = 'complete'
        elif counts[key] > 0:
            coverage[key] = 'lower_bound'
        else:
            coverage[key] = 'unavailable'
            counts[key] = None
    return dict(metrics=counts, coverage=coverage,
                issues={key: value for key, value in issues.items() if value}, courses=courses)
