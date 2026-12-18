"""Source-aware observations for newly generated R3 materials."""
from collections import Counter
from collections.abc import Mapping

from .crown import FIELDS, _count
from .outcomes import SCORE_FIELDS, row_chart_id, source_time

VERSION = 'publication-facts-r3.2'
ICONS = {'played': 0, 'silver': 1, 'gold': 2, 'dondaful': 3, 'donderfull': 3}


def conflicting(raw, source):
    if 'song_no' in raw and 'song_id' in raw and _count(raw,'song_id') != _count(raw,'song_no'):
        return True
    return (source == 'wahlap' and _count(raw, 'stage_cnt') == 0
            and any((_count(raw, k) or 0) > 0 for k in SCORE_FIELDS))


def record(raw, source):
    """Preserve independent measurements. Missing native facts remain absent."""
    if conflicting(raw, source):
        return {k:raw[k] for k in ('song_no', 'song_id', 'level') if k in raw}
    values = {k: _count(raw, k) for k in SCORE_FIELDS}
    rank = values['best_score_rank']
    if source != 'wahlap' and values['high_score'] == 0:
        values['high_score'] = None
    if rank is not None and rank > 8:
        values['best_score_rank'] = None
    if source == 'hiroba':
        from sakura_taiko_core.parser.hiroba import BADGE_NAME_TO_RANK
        icon_rank = BADGE_NAME_TO_RANK.get(raw.get('_hiroba_badge'))
        if rank != icon_rank:
            values['best_score_rank'] = None
        highest = ICONS.get(raw.get('_hiroba_crown'))
        for i, k in enumerate(FIELDS.values(), 1):
            if highest is None and values[k] == 0:
                values[k] = None
            elif highest is not None and i > highest and values[k]:
                for field in FIELDS.values():
                    values[field] = None
                break
            elif i == highest and not values[k]:
                # A crown icon establishes an attainment, never an attempt count.
                values[k] = None
        if values['stage_cnt'] == 0:
            values['stage_cnt'] = None
    elif source not in ('wahlap', 'merged-bind'):
        # Imports have no reliable native attempt/crown counters or source clocks.
        for field in ('stage_cnt', *FIELDS.values()):
            values[field] = None
        if not values['best_score_rank']:
            values['best_score_rank'] = None
    stage = values['stage_cnt']
    if stage is not None and any((values[k] or 0) > stage for k in FIELDS.values()):
        for field in FIELDS.values():
            values[field] = None
    result = {k:v for k,v in raw.items() if k not in SCORE_FIELDS}
    result.update((k,v) for k,v in values.items() if v is not None)
    if source != 'wahlap':
        result.pop('update_datetime', None)
        result.pop('highscore_datetime', None)
    return result


def project(current, player, at):
    rows = current.get('songs')
    meta = current.get('_meta') or {}
    if not isinstance(rows, list) or not isinstance(meta, Mapping):
        raise ValueError('missing Publication song list or invalid metadata')
    accounts = {str(meta[k]) for k in ('source_account','sourceAccount') if meta.get(k)}
    if accounts and accounts != {str(player)}:
        raise ValueError('different Publication account')
    source = meta.get('source')
    topology = meta.get('merge_topology', [])
    # Only the canonical u0 read model carries a member list. Its own PB,
    # counters and crowns can guide practice, never proof of a dated play.
    if source == 'merged-bind' or str(player).startswith('u0_'):
        if not (source == 'merged-bind' and str(player).startswith('u0_')
                and meta.get('full') is True and isinstance(topology, list)
                and 2 <= len(topology) <= 128 and all(
                    isinstance(s, str) and s.isascii() and s.isdecimal() and len(s) <= 25
                    for s in topology) and len(set(topology)) == len(topology)):
            raise ValueError('invalid merged Publication')
    elif topology != []:
        raise ValueError('ambiguous Publication source')
    if any(meta.get(k, []) != [] for k in ('mergeTopology', 'member_ids')):
        raise ValueError('ambiguous Publication source')
    seen, conflicts, reasons = {}, set(), Counter()
    for raw in rows:
        cid = row_chart_id(raw)
        if cid is None or _count(raw,'level') not in range(1,6):
            reasons['invalid_chart'] += 1
            continue
        duplicate = cid in seen and seen[cid] != raw
        seen[cid] = raw
        dates = [source_time(raw.get(k)) for k in ('highscore_datetime','update_datetime')]
        if duplicate or conflicting(raw, source) or any(t and t > at for t in dates):
            conflicts.add(cid)
    normalized = {}
    for cid, raw in seen.items():
        if cid in conflicts:
            continue
        row = record(raw, source)
        if 'song_no' not in row:
            row['song_no'] = _count(raw, 'song_id')
        normalized[cid] = row
    reasons['conflicting_or_future_chart'] = len(conflicts)
    return normalized, conflicts, dict(reasons)
