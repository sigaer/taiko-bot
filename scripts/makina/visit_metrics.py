"""Anonymous, account-level metrics for a single Shanghai cohort week.

Pure calculation. See visit_metrics_qa for the isolated read-only adapter.
No QQ identities, counters, scores, titles or event payloads enter this module.
"""
from bisect import bisect_left, insort
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta

from taiko_bot.makina.reward_weeks import SHANGHAI, WEEK, week_start

DAY = 86400
RETURN_PAGES = frozenset(('成长', '共同成长', '历史', '周计划', '状态', '任务', '委托', '本周练习记录',
                          '历史练习', '适用目标', '自主练习', '结算', '回忆', '回忆详情', '共同经历', '个人回忆', '回忆卡',
                          '收藏回忆', '取消收藏', '回信', '月报', '清单', '季度', '周年', '成长对照'))
MEMORY_PAGES = frozenset(('回忆详情', '回忆卡', '收藏回忆', '取消收藏'))
# These pages also answer when there is nothing to show. Only a subject proves that something was read.
SUBJECT_PAGES = MEMORY_PAGES | {'回信', '月报'}
LETTER_LIST, LETTER_PLAY = 7 * DAY, 14 * DAY


@dataclass(frozen=True)
class Window:
    week: int       # day 0 of the cohort, Monday 00:00
    since: int      # start of continuous, reliable ACK logging
    until: int      # exclusive observation cutoff, including delayed evidence

    def __post_init__(self):
        if week_start(self.week) != self.week or self.until <= self.week or self.until <= self.since:
            raise ValueError('Expected a Shanghai Monday and a later observation cutoff')

    @property
    def visit_cutoff(self):
        return min(self.until, self.week + 13 * WEEK)

    def includes(self, at):
        return self.week <= at < min(self.week + WEEK, self.until)


@dataclass(frozen=True)
class Visit:
    player: str
    at: int
    order: int
    page: str
    subject: str = ''
    score_key: str = ''
    kind: str = 'visit'
    copy_id: str = ''
    action_at: int | None = None


@dataclass(frozen=True)
class SheetCoverage:
    unverified: int = 0
    undated: int = 0
    repeated: int = 0
    legacy: int = 0
    unidentified: int = 0


@dataclass(frozen=True)
class Sample:
    # None means the source was not available. An empty sequence is a known empty source.
    visits: tuple[Visit, ...] | None
    sheets: tuple[tuple[str, int], ...] | None
    plays: tuple[tuple[str, int], ...] | None
    purchases: tuple[tuple[str, int, str], ...] | None
    created: dict[str, int]
    prior_weeks: dict[str, int]
    uncertain_play_accounts: int = 0
    sheet_coverage: SheetCoverage = SheetCoverage()
    first_wear: tuple[tuple[str, int, str], ...] = ()
    # (player, letter subject) -> ((target, chart), ...). Letters without candidates are left out.
    letters: dict[tuple[str, str], tuple[tuple[int | str, str], ...]] | None = None
    letter_plays: tuple[tuple[str, int, str], ...] = ()


def _date(at):
    return datetime.fromtimestamp(at, SHANGHAI).date()


def _rate(hits, total):
    return dict(hits=hits, eligible=total, rate=round(hits / total, 6) if total else None)


@dataclass
class Cohort:
    eligible: set
    hits: set
    pending: set

    def summary(self, group):
        mature = self.eligible & group
        return dict(_rate(len(self.hits & mature), len(mature)),
                    pending=len((self.pending & group) - mature))


def _follow(anchors, responses, duration, window, *, across_days=False, same_second=False):
    """Account enters once, with any matching mature anchor. Ignore immature successes."""
    cohort = Cohort(set(), set(), set())
    for player, at, subject in anchors:
        if not window.includes(at):
            continue
        if at + duration >= window.until:
            cohort.pending.add(player)
            continue
        cohort.eligible.add(player)
        timeline = responses.get((player, subject), ())
        # The left edge is open for a practice. A successful equip proves
        # ownership even when the purchase was in the same whole second.
        start = at if same_second else at + 1
        if across_days:
            next_day = datetime.combine(_date(at) + timedelta(days=1), datetime.min.time(), SHANGHAI)
            start = int(next_day.timestamp())
        index = bisect_left(timeline, start)
        if index < len(timeline) and timeline[index] <= at + duration:
            cohort.hits.add(player)
    return cohort


def _retention(first, weeks, number, window):
    if window.until < window.week + (number + 1) * WEEK:
        return Cohort(set(), set(), first), Cohort(set(), set(), first)
    returned = {p for p in first if number in weeks[p]}
    required = set(range(number + 1))
    continuous = {p for p in returned if required <= weeks[p]}
    return Cohort(first, returned, set()), Cohort(first, continuous, set())


def _engagement(visits, window):
    """Only affirmative facts. A different fingerprint can be a metadata-only update."""
    active, same, useful, returning, first = set(), set(), set(), set(), set()
    weeks = defaultdict(set)
    memories, outfits, replies = (defaultdict(list) for _ in range(3))
    opened, listed = {}, defaultdict(list)
    previous, last_copy = {}, {}
    # An unidentified delivery cannot be counted, but it does disprove that a later one was the first.
    unordered, prior_memories, prior_letters = {}, set(), set()
    total = unchanged = repeat = comparable = 0
    for v in visits:
        p = v.player
        if v.kind == 'unidentified':
            # Do not skip across an unorderable retry when comparing two observations.
            previous.pop(p, None)
            last_copy.pop(p, None)
            unordered.setdefault(p, v.at)
            key = p, v.subject
            if v.page in MEMORY_PAGES and key not in memories:
                prior_memories.add(key)
            if v.page == '回信' and key not in opened:
                prior_letters.add(key)
            continue
        prior = previous.get(p)
        week = (week_start(v.at) - window.week) // WEEK
        if window.includes(v.at):
            total += 1
            if not weeks[p] and unordered.get(p, window.week) >= window.week:
                first.add(p)
            if p not in active and prior and v.at - prior.at >= 28 * DAY:
                returning.add(p)
            active.add(p)
            if prior and v.score_key and prior.score_key == v.score_key:
                unchanged += 1
                same.add(p)
                if v.subject and (v.page == '装备' or
                                  v.page == '清单' and (v.subject == 'edit' or v.subject.startswith('add/')) or
                                  v.page in MEMORY_PAGES and (p, v.subject) in memories):
                    useful.add(p)
            if v.copy_id and p in last_copy:
                comparable += 1
                repeat += last_copy[p] == v.copy_id
        if v.copy_id:
            last_copy[p] = v.copy_id
        if v.page in RETURN_PAGES and (v.page not in SUBJECT_PAGES or v.subject):
            replies[p, ''].append(v.at)
        if v.page in MEMORY_PAGES and v.subject:
            memories[p, v.subject].append(v.at)
        if v.page == '回信' and v.subject:
            opened.setdefault((p, v.subject), v.at)
        acted = v.at if v.action_at is None else v.action_at
        if v.page == '清单' and v.subject.startswith('add/'):
            listed[p].append((acted, frozenset(v.subject.split('/')[1:])))
        if v.page == '装备' and v.subject:
            items = v.subject.split('/')[1:] if v.subject.startswith('wear/') else (v.subject,)
            for item in items:
                insort(outfits[p, item], acted)
        weeks[p].add(week)
        previous[p] = v
    cohorts = dict(unchanged_engagement=Cohort(same, useful, set()))
    for n in (4, 12):
        cohorts[f'w{n}'], cohorts[f'continuous_w{n}'] = _retention(first, weeks, n, window)
    anchors = ((p, times[0], key) for (p, key), times in memories.items() if (p, key) not in prior_memories)
    cohorts['memory_revisit_28d'] = _follow(anchors, memories, 28 * DAY, window, across_days=True)
    counts = dict(active_accounts=len(active), first_observed_accounts=len(first),
                  unchanged_share=_rate(unchanged, total), unconfirmed_visits=total - unchanged,
                  consecutive_copy_repeat=_rate(repeat, comparable))
    opened = {key: at for key, at in opened.items() if key not in prior_letters}
    return cohorts, counts, active, returning, replies, outfits, opened, listed


def _letters(opened, listed, sample, window):
    """First open of a letter with candidates, then only those candidates count."""
    anchors = [(p, at, subject) for (p, subject), at in opened.items() if sample.letters.get((p, subject))]
    added, played, plays = defaultdict(list), defaultdict(list), defaultdict(list)
    for p, at, chart in sample.letter_plays:
        plays[p].append((at, chart))
    for p, _, subject in anchors:
        targets, charts = zip(*sample.letters[p, subject])
        names = {str(target) for target in targets}
        added[p, subject] = sorted(at for at, items in listed.get(p, ()) if items & names)
        played[p, subject] = sorted(at for at, chart in plays[p] if chart in charts)
    return (_follow(anchors, added, LETTER_LIST, window),
            _follow(anchors, played, LETTER_PLAY, window) if sample.plays is not None else None)


def _frequency_bands(group, sample, window):
    bands = defaultdict(set)
    for p in group:
        frequency = sample.prior_weeks.get(p, 0)
        if frequency:
            band = 'one_week' if frequency == 1 else 'four_weeks' if frequency == 4 else 'two_or_three_weeks'
        elif p in sample.created and window.since <= sample.created[p] < window.week + WEEK:
            band = 'new_profile'
        else:
            band = 'unknown_history'
        bands[band].add(p)

    return bands


def report(sample, window):
    """Reduce a closed snapshot to counts. Never return account, subject or request keys."""
    observed = sorted((v for v in sample.visits or () if window.since <= v.at < window.visit_cutoff),
                      key=lambda v: (v.at, v.order))
    held = {v.player for v in observed if window.includes(v.at) and v.kind == 'held_sheet'}
    new_sheets = [p for p, at in sample.sheets or () if window.includes(at)]
    sheets = set(new_sheets)
    plays = {(p, at, '') for p, at in sample.plays or () if window.includes(at)}
    paid = [r for r in sample.purchases or () if window.includes(r[1])]
    exact = {p for p, *_ in plays}
    coverage = dict(new_sheet_accounts=None, held_sheet_accounts=None, exact_play_accounts=None,
                    purchase_accounts=len({p for p, *_ in paid}) if sample.purchases is not None else None)
    if sample.sheets is not None:
        stats = sample.sheet_coverage
        verified = len(new_sheets) + stats.unidentified
        coverage.update(new_sheet_accounts=len(sheets), unverified_sheet_rows=stats.unverified,
                        undated_sheet_rows=stats.undated, repeated_sheet_rows=stats.repeated,
                        legacy_sheet_rows=stats.legacy, unidentified_sheet_rows=stats.unidentified,
                        dated_sheet_proof=_rate(verified, verified + stats.unverified),
                        identifiable_new_sheet_rows=_rate(len(new_sheets) - stats.legacy, verified))
    if sample.plays is not None:
        coverage.update(exact_play_accounts=len(exact), uncertain_play_accounts=sample.uncertain_play_accounts,
                        play_clock=_rate(len(exact), len(exact) + sample.uncertain_play_accounts))
    result = dict(week=_date(window.week).isoformat(), coverage=coverage,
                  since=datetime.fromtimestamp(window.since, SHANGHAI).isoformat(),
                  until=datetime.fromtimestamp(window.until, SHANGHAI).isoformat(),
                  letter_to_list=None, letter_to_play=None, metrics=None)
    if sample.visits is None:
        return dict(result, status='no_receipt_table')
    if window.week < window.since:
        return dict(result, status='before_tracking')
    if window.until < window.week + WEEK:
        return dict(result, status='partial_week')
    result['status'] = 'complete_week'
    coverage['held_sheet_accounts'] = len(held)
    coverage['unidentified_rows'] = sum(v.kind == 'unidentified' and window.includes(v.at) for v in observed)
    visits = [v for v in observed if v.kind in ('visit', 'unidentified')]
    cohorts, counts, active, returning, replies, outfits, opened, listed = _engagement(visits, window)
    cohorts['recommendation_access'] = (Cohort(sheets | held, active, set())
                                         if sample.sheets is not None else None)
    cohorts['practice_return_7d'] = (_follow(plays, replies, WEEK, window) if sample.plays is not None else None)
    # A first equip can be proven by the permanent memory even if its reply
    # failed. It never turns that failed request into an active visit.
    for player, at, item in sample.first_wear:
        if window.week <= at < window.until:
            insort(outfits[player, item], at)
    cohorts['equipped_14d'] = (_follow(paid, outfits, 14 * DAY, window, same_second=True)
                               if sample.purchases is not None else None)
    cohorts['letter_to_list_7d'], cohorts['letter_to_play_14d'] = (
        _letters(opened, listed, sample, window) if sample.letters is not None else (None, None))
    identified = counts['unchanged_share']['eligible']
    coverage['identifiable_visit_rows'] = _rate(identified, identified + coverage['unidentified_rows'])
    group = active | sheets | held | exact | {p for p, *_ in paid}
    bands = _frequency_bands(group, sample, window)
    # An account that joined during the four baseline weeks was not observed for all of them, so its
    # one, two or three verified weeks are a lower bound and no sign of a low frequency.
    baseline = week_start(window.since) - 4 * WEEK
    coverage['short_history_accounts'] = sum(sample.created.get(p, baseline) > baseline for p in group
                                             if 0 < sample.prior_weeks.get(p, 0) < 4)

    def summarize(accounts):
        return {name: metric.summary(accounts) if metric is not None else None
                for name, metric in cohorts.items()}

    result.update(counts, metrics=summarize(group), baseline={b: summarize(g) for b, g in sorted(bands.items())},
                  returning_accounts=len(returning))
    result.update(letter_to_list=result['metrics']['letter_to_list_7d'],
                  letter_to_play=result['metrics']['letter_to_play_14d'])
    return result
