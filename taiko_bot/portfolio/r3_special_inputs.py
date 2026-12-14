"""Personal references shared by the three R3 specialist sources for one decision."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from .inputs import read_constants
from statistics import median

from sakura_taiko_core.parser.v2_dataset import parse_v2_dataset_csv
from sakura_taiko_core.score.v2 import compute_all_v2_from_userdata_records

from .crown import _count
from .inputs import read, stamp
from .specialist_p2_profile import PROFILE


@lru_cache(maxsize=2)
def _dataset(path, file_stamp):
    return parse_v2_dataset_csv(read_constants(path), loaded_at_monotonic=0)


@lru_cache(maxsize=2)
def rating_config(path, file_stamp):
    return read(path)


def bound(entry):
    timing = entry.get('timing') or {}
    return (not entry.get('error') and bool(entry.get('sourceHash'))
            and timing.get('sourceHash') == entry['sourceHash']
            and type(entry.get('notes')) is int and entry['notes'] > 0
            and timing.get('notes') == entry['notes'])


@dataclass
class Inputs:
    dataset: object
    stats: list
    records: dict
    observed: set
    available: set


def prepare(current, songs, index, families, ambiguous):
    path = Path(songs) / 'constants_id_v2.csv'
    dataset = _dataset(path, stamp(path))
    observed, records = set(), {}
    available = {(r['song'], r['course']) for cid, r in index.items()
                 if cid not in ambiguous and bound(r)}
    for row in current['songs']:
        song, level = _count(row, 'song_no'), _count(row, 'level')
        if not song or level not in range(1, 6):
            continue
        key = (song, level)
        observed.add((families.get(song, song), level))
        if key not in available:
            continue
        notes = index[f'song:{song}:course:{level}']['notes']
        counts = [_count(row, k) for k in ('good_cnt', 'ok_cnt', 'ng_cnt')]
        if None in counts or sum(counts) != notes:
            continue
        # A cumulative DF must not replace the performance of another attempt.
        if (_count(row, 'dondaful_combo_cnt') or 0) and counts[0] != notes:
            continue
        records[key] = row
    rated = [row for key, row in records.items() if key in dataset.song_map and
             dataset.song_map[key].total_notes == index[f'song:{key[0]}:course:{key[1]}']['notes']]
    stats = compute_all_v2_from_userdata_records(rated, song_map=dataset.song_map,
                                                 default_ids=families, profile=PROFILE)
    return Inputs(dataset, stats, records, observed, available)


def reference(stats, attr, families, records, as_of):
    top = sorted(stats, key=lambda r: (-getattr(r, attr), r.song_id, r.level))[:20]
    if not top:
        return None
    count = len({families.get(r.song_id, r.song_id) for r in top})
    accuracy = median(r.accuracy for r in top)
    dispersion = median(abs(r.accuracy - accuracy) for r in top)
    decision = datetime.fromisoformat(as_of)
    cutoff = decision.date()
    ages = []
    for r in top:
        date = records[(r.song_id, r.level)].get('highscore_datetime')
        try:
            age = (cutoff - datetime.fromisoformat(date).date()).days
        except (ValueError, TypeError):
            continue
        if 0 <= age:
            ages.append(age)
    age = median(ages) if ages else None
    # Recency refers to recorded PB observations, not account activity or attempts.
    scope = ('single' if count == 1 else 'sparse' if count < 5 else
             'local' if count < 10 else 'broad' if count < 20 else 'full')
    cautions = []
    if count < 10:
        cautions.append('limited_family_coverage')
    if dispersion > .04:
        cautions.append('varied_reference_accuracy')
    if len(ages) * 2 < len(top):
        cautions.append('undated_reference')
    if age is not None and age > 180:
        cautions.append('historical_reference')
    confidence = '有限' if cautions else '中'
    valid_until = None
    if confidence == '中':
        first_stale_day = cutoff + timedelta(days=int(180 - age) + 1)
        valid_until = datetime.combine(first_stale_day, time.min, decision.tzinfo).isoformat()
    return dict(count=len(top), families=count, coverage=scope, cautions=cautions,
                validUntil=valid_until, medianAccuracy=accuracy,
                medianBadRate=median(r.bad_rate if hasattr(r, 'bad_rate') else
                                     r.bad / (r.great + r.good + r.bad) for r in top),
                accuracyMAD=dispersion, courses=sorted({r.level for r in top}),
                medianPBAgeDays=age, dated=len(ages), confidence=confidence)
