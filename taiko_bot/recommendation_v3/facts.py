"""One vote per canonical family and separate admission from the official Rating input."""
from taiko_bot.portfolio.crown import _count, is_completed
from taiko_bot.portfolio.outcomes import source_time
from taiko_bot.portfolio.r3_facts import conflicting


def valid(row, chart):
    return (chart and not conflicting(row, 'wahlap') and (_count(row, 'stage_cnt') or 0) > 0
            and 0 < (_count(row, 'high_score') or 0) <= 2_000_000
            and all(_count(row, k) is not None for k in ('good_cnt', 'ok_cnt', 'ng_cnt'))
            and sum(_count(row, k) for k in ('good_cnt', 'ok_cnt', 'ng_cnt')) == chart.total_notes)


def observations(records, cat):
    # Keep a tombstone for malformed or conflicting plays. Never relabel as unseen.
    result = {}
    for row in records:
        key = _count(row, 'song_no'), _count(row, 'level')
        if key[1] not in (4, 5):
            continue
        family = cat.family(key)
        result[family] = row if family not in result and valid(row, cat.songs.get(key)) else None
    return result


def clear_proof(row):
    if not row or not is_completed('clear', row):
        return False
    return all((_count(row, k) or 0) <= _count(row, 'stage_cnt')
               for k in ('clear_cnt', 'full_combo_cnt', 'dondaful_combo_cnt'))


def outcome(before, after, start, end):
    """A counter increase within a verified window, never an assumed failure."""
    if not after:
        return None
    when = source_time(after.get('update_datetime'))
    if not when or not start < when.timestamp() <= end:
        return None
    if before and (_count(after, 'stage_cnt') <= _count(before, 'stage_cnt')
                   or _count(after, 'high_score') < _count(before, 'high_score')):
        return None
    return _count(after, 'high_score')
