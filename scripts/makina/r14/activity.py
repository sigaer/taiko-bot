"""A-grade visible date lower bounds; never treat synchronization as a play."""
from collections import Counter
from datetime import timedelta
from .common import ZONE, NI, distribution, binary, partition


def inspect(grant, now, known_songs):
    from taiko_bot.makina.evidence import capture_many, _complete_counters, source_time
    from taiko_bot.portfolio.outcomes import row_chart_id
    charts = {row_chart_id(r) for r in grant.current.get('songs', [])}
    charts = {c for c in charts if c and int(c.split(':')[1]) in known_songs and c.rsplit(':',1)[-1] in ('1','2','3','4','5')}
    observations = capture_many(grant, charts)
    clocks, reasons = [], Counter()
    visible, on_shelf = 0, 0
    for chart, item in observations.items():
        if not _complete_counters(item) or item['record']['stage_cnt'] < 1:
            reasons['unverified_counter_or_unplayed'] += 1
            continue
        visible += 1
        on_shelf += chart in grant.eligible
        if grant.source != 'wahlap':
            reasons['source_does_not_prove_play_time'] += 1
            continue
        played, synced = source_time(item['lastPlayAt']), source_time(item['syncedAt'])
        if played is None:
            reasons['missing_native_play_clock'] += 1
        elif synced is None or not played <= synced <= now:
            reasons['invalid_clock_order_or_future'] += 1
        else:
            clocks.append((chart, played.astimezone(ZONE)))
    windows = {}
    for days in (28,56,84):
        recent = [(c,t) for c,t in clocks if now-timedelta(days=days) <= t <= now]
        windows[days] = dict(days=len({t.date() for _,t in recent}), charts=len(recent),
                             weeks=len({(t-timedelta(days=t.weekday())).date() for _,t in recent}))
    return dict(windows=windows, dated=len(clocks), visible=visible, on_shelf=on_shelf,
                last_days=min(((now-t).total_seconds()/86400 for _,t in clocks), default=None),
                reasons=reasons, source=grant.source)


def aggregate(rows):
    n = len(rows)
    result = {'population': n, 'denominator': 'verified readable native grants; clocks need complete native counters',
              'interpretation': 'latest visible per-chart play date lower bounds, not sessions or total plays',
              'exact_total_sessions': NI, 'missing_date_is_inactivity': False,
              'accounts_with_any_trusted_clock': binary(sum(r['dated']>0 for r in rows), n),
              'last_trusted_play_days_ago': distribution(r['last_days'] for r in rows if r['last_days'] is not None),
              'windows': {}}
    for d in (28,56,84):
        result['windows'][str(d)] = dict(
            active_accounts=binary(sum(r['windows'][d]['days']>0 for r in rows), n),
            visible_dates_positive_only=distribution(r['windows'][d]['days'] for r in rows if r['windows'][d]['days']),
            visible_charts_positive_only=distribution(r['windows'][d]['charts'] for r in rows if r['windows'][d]['charts']),
            visible_weeks_positive_only=distribution(r['windows'][d]['weeks'] for r in rows if r['windows'][d]['weeks']))
    reasons = Counter()
    # Count distinct affected accounts, never release counts from <10 contributors.
    for r in rows:
        reasons.update(r['reasons'].keys())
    result['clock_issue_accounts_nonexclusive'] = partition(reasons)
    result['score_on_current_shelf_positive_only'] = distribution(r['on_shelf'] for r in rows if r['visible'])
    result['score_outside_current_shelf_positive_only'] = distribution(r['visible']-r['on_shelf'] for r in rows if r['visible'])
    return result
