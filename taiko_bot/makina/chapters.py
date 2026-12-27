"""R2.5 twelve-week chapters, anniversary letters and long comparisons.

One row of makina_review per finished period, written by the first settlement after it ends. A period that is
still open is counted when it is viewed. Late evidence updates the same row and raises its revision.
"""
from dataclasses import dataclass, replace
from datetime import datetime, time
import json
import re

from taiko_bot.portfolio.acceptance import digest
from . import chapter_windows, companion_projection, first_delivery, habits, voice
from .continuous_history import news
from .chapter_evidence import compare, first_sheet, in_period, month_of, summarize, unpack
from .display_projection import BADGES
from .features import Hint
from .story_book import SEASONS, STORIES
from .ledger import encode
from .presentation import chapters as pages
from .presentation.copy import BINDING_SCOPE
from .qq import Command
from .reward_weeks import SHANGHAI, WEEK, week_start
from .release_calendar import ANCHOR as SEASON_ANCHOR, SEASON, SEASON_WEEKS, anniversary

PROLOGUE = '序章'

PAGES = {'季度': 'season', '周年': 'anniversary', '成长对照': 'compare', '习惯提示': 'habit_setting'}
LAYOUTS = {'season': pages.season, 'anniversary': pages.anniversary, 'compare': pages.compare,
           'habit_setting': pages.habit_setting}
COMPARE_SIZE = 4
SEASON_NEWS, YEAR_NEWS = 14 * 86400, 7 * 86400
YEAR_SOON = 7 * 86400


# --- calendar ---------------------------------------------------------------------------------------------------

def season_at(stamp):
    """0 is the prologue: the twelve weeks before the shared calendar begins, and anything earlier."""
    return 0 if stamp < SEASON_ANCHOR else (stamp - SEASON_ANCHOR) // SEASON + 1


def season_bounds(number):
    if number == 0:
        # As long as any chapter, so that reading it stays bounded for a player with years of history.
        return SEASON_ANCHOR - SEASON, SEASON_ANCHOR
    start = SEASON_ANCHOR + (number - 1) * SEASON
    return start, start + SEASON


def season_name(number):
    return f'第 {number} 章' if number else PROLOGUE


def _season_command(number):
    return f'makina 季度 {number or PROLOGUE}'


def _day(stamp):
    return datetime.fromtimestamp(stamp, SHANGHAI).date()


def _midnight(day):
    return int(datetime.combine(day, time(), SHANGHAI).timestamp())


def year_bounds(origin, number):
    first = _day(origin)
    return _midnight(anniversary(first, number - 1)), _midnight(anniversary(first, number))


def years_since(origin, now):
    first, today = _day(origin), _day(now)
    years = today.year - first.year
    return years - (today < anniversary(first, years))


@dataclass(frozen=True, slots=True)
class Origin:
    at: int
    kind: str  # 'delivery', 'visit' or 'record'
    missing: bool  # practice existed before anything that can be dated as a beginning


def origin(conn, player, now):
    """The earliest confirmable start, from the receipt pointer and four single-row seeks."""
    params = (player, player, *first_delivery.date_args(conn, player), player)
    rows = {row[0]: row[1] for row in conn.execute(f"""
        SELECT 'record' AS kind,created_at AS at FROM player WHERE player=?
        UNION ALL SELECT 'visit',delivered_at FROM (SELECT delivered_at FROM makina_visit
            WHERE player=? AND kind='visit' ORDER BY delivered_at,id LIMIT 1) v
        UNION ALL SELECT 'delivery',at FROM ({first_delivery.DATE}) t
        UNION ALL SELECT 'archive',week FROM (SELECT week FROM mission
            WHERE player=? ORDER BY week,id LIMIT 1) m""", params)}
    found = [(rows[kind], order, kind) for order, kind in enumerate(('delivery', 'visit', 'record'))
             if rows.get(kind) and 0 < rows[kind] <= now]
    if not found:
        return None
    at = min(found)[0]
    # Several of them usually fall on one day. Name the most telling.
    kind = next(kind for stamp, _, kind in sorted(found, key=lambda row: row[1]) if _day(stamp) == _day(at))
    # Before enrollment existed an unnamed start can be incomplete.
    # Choosing one's own song from the first visit is a complete start.
    return Origin(at, kind, 'archive' in rows or (at < SEASON_ANCHOR and not rows.get('delivery')))


# --- settlement -------------------------------------------------------------------------------------------------

def _season(conn, grant, number, now, kept=(), *, rows=None):
    return dict(v=1, **summarize(conn, grant, *season_bounds(number), now, kept=kept, rows=rows))


def _year(conn, grant, start, number, now, kept=(), *, rows=None):
    facts = summarize(conn, grant, *year_bounds(start.at, number), now, moments=4, breakthroughs=3, gap_days=56,
                      introduction=number == 1, kept=kept, rows=rows, annual=True)
    return dict(v=1, **facts, origin=dict(at=start.at, kind=start.kind, missing=start.missing))


def _ended(start, now):
    """(kind, number, first second, end) of every finished period since the beginning."""
    for number in range(season_at(start.at), season_at(now)):
        yield 'season', number, *season_bounds(number)
    for number in range(1, years_since(start.at, now) + 1):
        yield 'year', number, *year_bounds(start.at, number)


def settle(conn, grant, now, state):
    player = grant.player_id
    start = state.pop('calendar_origin', None) or origin(conn, player, now)
    changed = state.pop('calendar_changed', False)
    if not start:
        return
    # Weekly rollover already settles chapters. An anniversary can arrive midweek even with the
    # exact same Publication. Schedule it once on the existing cursor, preserving any earlier grace.
    anniversary_at = year_bounds(start.at, years_since(start.at, now) + 1)[1]
    if now < anniversary_at < week_start(now) + WEEK:
        conn.execute('UPDATE practice_sync_cursor SET next_grace=? WHERE player=? '
                     'AND (next_grace IS NULL OR next_grace>?)', (anniversary_at, player, anniversary_at))
    periods = list(_ended(start, now))
    if not periods:
        return
    stored = {(kind, first) for kind, first in conn.execute(
        "SELECT kind,start_at FROM makina_review WHERE player=? AND kind IN ('season','year')", (player,))}
    years = sorted(first for kind, first in stored if kind == 'year')
    moved = []
    # The same numbered letter follows a newly proved earlier origin.
    # Moving keys oldest first avoids collisions and keeps its creation time.
    if years and year_bounds(start.at, 1)[0] < years[0]:
        # A full-year shift can reuse the former first key for a new
        # second letter. That key is free once its owner has moved.
        stored.difference_update(('year', first) for first in years)
        moved = [(a, b, json.loads(raw)) for a, b, raw in conn.execute(
            "SELECT start_at,end_at,payload FROM makina_review WHERE player=? AND kind='year'", (player,))]
    else:
        years = []
    # A sync also repeats plays of open goals that are already known. Only new facts reopen a finished period.
    touched = set(news(conn, player, now, before=max(end for _, _, _, end in periods)))
    pending = []
    for period in periods:
        kind, _, first, end = period
        if (kind, first) not in stored or (kind == 'year' and changed) or any(
                low is not None and high is not None and first <= low and high < end for low, high in touched):
            pending.append(period)
    for (kind, number, first, end), rows in chapter_windows.together(conn, player, pending):
        kept = []
        if (kind, first) in stored:
            if old := _stored(conn, player, kind, first):
                kept.append(old[0])
        elif kind == 'year':
            kept.extend(body for a, b, body in moved if a < end and first < b)
        payload = (_season(conn, grant, number, now, kept, rows=rows) if kind == 'season'
                   else _year(conn, grant, start, number, now, kept, rows=rows))
        if kind == 'year' and number <= len(years):
            conn.execute("UPDATE makina_review SET start_at=?,end_at=?,basis=?,payload=?,updated_at=?,revision=revision+1 "
                         "WHERE player=? AND kind='year' AND start_at=?",
                         (first, end, digest(payload), encode(payload), now, player, years[number - 1]))
            continue
        conn.execute('INSERT INTO makina_review(player,kind,start_at,end_at,basis,payload,created_at,updated_at,revision) '
                     'VALUES(?,?,?,?,?,?,?,?,1) ON CONFLICT(player,kind,start_at) DO UPDATE SET basis=excluded.basis,'
                     'payload=excluded.payload,updated_at=excluded.updated_at,revision=makina_review.revision+1 '
                     'WHERE makina_review.basis<>excluded.basis',
                     (player, kind, first, end, digest(payload), encode(payload), now, now))


# --- commands ---------------------------------------------------------------------------------------------------

def parse(tail):
    if tail in ('季度 ' + PROLOGUE, '季度 0'):
        return Command('季度', number=0)
    match = re.fullmatch(r'季度\s+(?:(序章|0)|(?:第)?([1-9][0-9]{0,3})章?)\s+随笔', tail)
    if match:
        return Command('季度', number=int(match[2] or 0), preference='随笔')
    match = re.fullmatch(r'(季度|周年|成长对照)(?:\s+(?:第)?([1-9][0-9]{0,3})(?:章|年|页)?)?', tail)
    if match:
        number = int(match[2]) if match[2] else None
        return Command(match[1], page=number or 1) if match[1] == '成长对照' else Command(match[1], number=number)
    match = re.fullmatch(r'习惯提示(?:\s+(开|关))?', tail)
    if match:
        return Command('习惯提示', 'r2.habits' if match[1] else 'view', preference=match[1])
    return None


def act(conn, grant, command, now, *, receipt=None):
    if command.verb != 'r2.habits' or command.preference not in ('开', '关'):
        raise ValueError('未知操作')
    habits.switch(conn, grant.player_id, command.preference == '开', now)
    return 'habits_on' if command.preference == '开' else 'habits_off'


def subject(command, state):
    return state['feature'].get('subject', '')


# --- page facts -------------------------------------------------------------------------------------------------

def _stored(conn, player, kind, first):
    row = conn.execute('SELECT payload,revision,updated_at FROM makina_review WHERE player=? AND kind=? AND start_at=?',
                       (player, kind, first)).fetchone()
    try:
        payload = json.loads(row[0]) if row else None
    except ValueError:
        payload = None
    return (payload, row[1], row[2]) if payload and payload.get('v') == 1 else None


def _numbers(conn, player, payload):
    """Which of the shown moments the player can open as a card of their own."""
    keys = sorted({key for row in payload['moments'] for key in row.get('keys', ())})
    if not keys:
        return {}
    return dict(conn.execute('SELECT memory_key,number FROM personal_memory WHERE player=? AND memory_key IN ('
                             + ','.join('?' for _ in keys) + ')', (player, *keys)).fetchall())


def _season_view(conn, grant, number, now, *, links=True):
    player, current = grant.player_id, season_at(now)
    start = origin(conn, player, now)
    first = season_at(start.at) if start else current
    number = current if number is None else number
    view = dict(kind='season', number=number, current=current, first=first, subject=f'season/{number}',
                origin=start.at if start else now, now=now)
    if not first <= number <= current:
        return dict(view, payload=None, subject='')
    kept = _stored(conn, player, 'season', season_bounds(number)[0]) if number < current else None
    payload, revision, updated = kept or (_season(conn, grant, number, now), 1, None)
    return dict(view, payload=payload, revision=revision, updated=updated,
                memories=_numbers(conn, player, payload) if links else {})


def _year_view(conn, grant, number, now, *, links=True):
    player = grant.player_id
    start = origin(conn, player, now)
    if not start:
        return dict(kind='year', number=0, years=0, payload=None, subject='', origin=now, now=now)
    years = years_since(start.at, now)
    number = years if number is None else number
    view = dict(kind='year', number=number, years=years, origin=start.at, now=now, subject=f'year/{number}',
                start=start, days=(_day(now) - _day(start.at)).days)
    if number > years:
        return dict(view, payload=None, subject='')
    if number < 1:
        # Before the first anniversary there is a beginning to look back on, not a letter.
        facts = summarize(conn, grant, _midnight(_day(start.at)), now + 1, now, moments=1)
        return dict(view, payload=None, early=facts, subject='year/0')
    kept = _stored(conn, player, 'year', year_bounds(start.at, number)[0])
    payload, revision, updated = kept or (_year(conn, grant, start, number, now), 1, None)
    return dict(view, payload=payload, revision=revision, updated=updated,
                memories=_numbers(conn, player, payload) if links else {})


# Said when the voice book has no line for the scene. None of these claims a fact.
SPARE = dict(season_open='这一页先留白。你想翻的时候，我也在。', season_close='这一章收好了。想回看的时候，它一直在这里。',
             anniversary_letter='周年快乐。这封信，慢慢看就好。',
             compare='把起点和现在放在一起看，变化就清楚了。')


def _speak(state, view, scene, facts, number=0):
    """A kept page should read the same tomorrow, so its line follows the period instead of a rotation."""
    bond = state['profile']['bond_level'] if state else 1
    # An empty period gets only words that suit an empty page. A line that would fall back to its spare text has a missing or overlong fact.
    said = [(line.id, text) for line in voice.BOOK
            if facts.get('records') != 0 and line.scene == scene and line.minimum <= bond <= line.maximum
            and all(facts.get(name) for name in line.required) and (text := line.say(facts)) != line.fallback]
    if not said:
        return dict(view, voice=SPARE[scene])
    copy_id, text = said[number % len(said)]
    if state is not None:
        state['visit_trace'] = dict(copy_id=copy_id)
    return dict(view, voice=text)


def _long_text(name, number=0):
    """Paragraphs of a prepared letter, or nothing while the story book has none."""
    found = [STORIES[key] for key in sorted(STORIES) if key == name or key.startswith(name + '/')]
    text = found[number % len(found)].paragraphs if found else ()
    return tuple(line for line in text if '{' not in line)


def _essay(number):
    """One of 真希奈's three essays for the season in the middle of this chapter, in turn."""
    def season(n):
        first, end = season_bounds(n)
        return voice.season_scene((first + end) // 2)
    here = season(number)
    turn = sum(season(n) == here for n in range(number))
    return STORIES[SEASONS[here][turn % len(SEASONS[here])]]


def _speak_season(state, view):
    payload, number = view['payload'], view['number']
    weeks = len(payload['weeks'])
    facts = dict(records=payload['records'], charts=payload['charts'], weeks=weeks, chapter=season_name(number),
                 quiet=weeks <= 4)
    return _speak(state, view, 'season_open' if number == view['current'] else 'season_close', facts, number)


def _speak_year(state, view, catalog):
    payload, number = view['payload'], view['number']
    song = catalog.get(payload['first']['chart']) if number == 1 and payload['first'] else None
    facts = dict(records=payload['records'], charts=payload['charts'], years=number, title=song.name if song else '',
                 partial=payload['origin']['missing'], sparse=0 < payload['records'] <= 3)
    return _speak(state, view, 'anniversary_letter', facts, number)


def attach(conn, grant, state, command, now):
    player = grant.player_id
    if command.page_name == '季度':
        view = _season_view(conn, grant, command.number, now)
        if not view['payload']:
            return view
        if command.preference:
            return dict(view, essay=True, subject=view['subject'] + '/essay')
        view['habits'] = habits.read(conn, player, now).items if view['number'] == view['current'] else ()
        return _speak_season(state, view)
    if command.page_name == '周年':
        view = _year_view(conn, grant, command.number, now)
        return _speak_year(state, view, grant.display_charts) if view['payload'] else view
    known = habits.read(conn, player, now)
    if command.page_name == '习惯提示':
        return dict(kind='habits', habits=known, outcome=state.get('collection_outcome', ''), subject='')
    found = compare(conn, grant, command.page, COMPARE_SIZE)
    view = dict(kind='compare', habits=known, page=command.page, sheet=first_sheet(conn, player),
                has_history=bool(state.get('achievement_counts', {}).get('practice')),
                subject=f'compare/{command.page}', **found)
    if not found['rows']:
        return view
    facts = dict(charts=found['total'] if found['total'] > 1 else 0)
    if len(found['rows']) == 1:
        row, = found['rows']
        song, gain = grant.display_charts.get(row['chart']), row['after'] - row['before']
        facts.update(before=f"{row['before']:,}", after=f"{row['after']:,}", delta=f'{gain:,}' if gain > 0 else '',
                     flat=not gain, title=song.name if song else '')
    return _speak(state, view, 'compare', facts, command.page)


def _opened(conn, player, page, key, since):
    return conn.execute("SELECT 1 FROM makina_visit WHERE player=? AND kind='visit' AND delivered_at>=? AND page=? "
                        'AND subject=? LIMIT 1', (player, since, page, key)).fetchone() is not None


def hints(conn, grant, state, now):
    """A finished chapter for two weeks and an anniversary for one, until it has been opened."""
    player, found = grant.player_id, []
    number = season_at(now) - 1
    end = season_bounds(number)[1] if number >= 0 else now
    if number >= 0 and now - end < SEASON_NEWS:
        kept = _stored(conn, player, 'season', season_bounds(number)[0])
        if kept and kept[0]['records'] and not _opened(conn, player, '季度', f'season/{number}', end):
            found.append(Hint(88, f'{season_name(number)}已经收好，可以翻开看看了。', '季度纪念卡', _season_command(number)))
    start = ((state or {}).get('companion') or {}).get('origin') or origin(conn, player, now)
    years = years_since(start.at, now) if start else 0
    if years:
        day = year_bounds(start.at, years)[1]
        if now - day < YEAR_NEWS and not _opened(conn, player, '周年', f'year/{years}', day):
            found.append(Hint(95, '这一年写成了一封信，等你来拆。', '打开周年信', 'makina 周年'))
    if start and not found:
        left = year_bounds(start.at, years + 1)[1] - now
        if 0 < left <= YEAR_SOON:
            found.append(Hint(90, f'再过 {-(-left // 86400)} 天，就满 {years + 1} 周年了。', '看看这一年', 'makina 周年'))
    return found


# --- display ----------------------------------------------------------------------------------------------------

def _date(stamp):
    return datetime.fromtimestamp(stamp, SHANGHAI).strftime('%Y.%m.%d')


def _period(first, end):
    return f'{_date(first)} 至 {_date(end - 1)}'


def _title(song):
    return f'《{song.name}》'


def _keepsake(row, catalog, memories=(), *, period=None):
    item = unpack(row) if row else None
    if item is None or item.chart not in catalog or (period and not in_period(item, *period)):
        return None
    shown = companion_projection._record(item, catalog)
    number = next((memories[key] for key in item.keys if key in memories), None)
    # A plain-text record repeats the attribution on its own line. The card already prints the detail.
    result, _, note = shown.result.partition('\n')
    if not note or not shown.detail.endswith(note):
        result = shown.result
    # The days are in the detail line. Whether they were a long wait depends on how often this player comes.
    labels = ' · '.join(label for label in shown.labels.split(' · ') if label != '终于等到这一天')
    return pages.Keepsake(shown.chart, shown.date, result, shown.detail, labels, number)


def _keepsakes(payload, catalog, memories, first, end):
    cards, said = [], set()
    for row in payload['moments'][:payload.get('excerpt_count')]:
        card = _keepsake(row, catalog, memories, period=(first, end))
        if card:
            # The same tag under every page of one letter reads like a stamp.
            cards.append(replace(card, labels='') if card.labels in said else card)
            said.add(card.labels)
    return tuple(cards)


def _strides(payload, catalog, moments):
    told = {(card.chart, card.result.rpartition('个人最佳 ')[2]) for card in moments}
    result = []
    for row in payload['breakthroughs']:
        song = catalog.get(row['chart'])
        scores = f"{row['before']:,} → {row['after']:,} 分"
        if song and (song, scores) not in told:
            dates = tuple(dict.fromkeys((_date(row['first'][0]), _date(row['last'][1]))))
            result.append(pages.Stride(song, row['before'], row['after'], ' 至 '.join(dates)))
    return tuple(result)


CROWNS = companion_projection.CROWNS


def _crown_text(payload):
    return '、'.join(f'{CROWNS[kind]} {count} 顶' for kind, count in payload['crowns'])


def _figures(payload):
    values = (('练习记录', payload['records'], '条'), ('不同谱面', payload['charts'], '张'),
              ('达成目标', payload['goals'], '项'), ('金合格', payload['golds'], '项'),
              ('新皇冠', sum(count for _, count in payload['crowns']), '顶'), ('刷新最佳', payload['bests'], '张'))
    return tuple(row for row in values if row[1])


def _theme(payload, catalog, opening=False):
    """The chapter's own name comes from its largest verifiable trait, with the reason beside it."""
    records, crowns = payload['records'], sum(count for _, count in payload['crowns'])
    if not records:
        return '新的一章' if opening else '留白的一章', ''
    if records <= 3:
        return '刚刚开头' if opening else '短短几拍', ''
    if payload['directions'] and payload['directions'][0][1] >= 3:
        label, weeks, _ = payload['directions'][0]
        return f'{label}之章', f'有 {weeks} 周练过{label}专项'
    if crowns >= 3:
        return '皇冠之章', '记下了' + _crown_text(payload)
    if payload['golds'] >= 5:
        return '金色之章', f"{payload['golds']} 项目标拿到了金合格"
    song = catalog.get((payload['favorite'] or {}).get('chart'))
    if song and payload['favorite']['weeks'] >= 4:
        return '熟悉的旋律', f"{_title(song)}出现在 {payload['favorite']['weeks']} 周里"
    if payload['bests'] >= 3:
        return '一步一步往前', f"{payload['bests']} 张谱面刷新了个人最佳"
    if payload['charts'] >= 8:
        return '各色鼓点', f"走过了 {payload['charts']} 张不同谱面"
    return '按自己的节奏', ''


def _favorite(payload, catalog):
    row = payload['favorite']
    song = catalog.get(row['chart']) if row else None
    if not song:
        return None
    text = f"{row['weeks']} 周里都有它，一共 {row['records']} 条记录" if row['weeks'] > 1 else f"一共 {row['records']} 条记录"
    return pages.Favorite(song, text)


def _gap_text(gap):
    return f'{_date(gap[0])} 到 {_date(gap[1])} 之间没有新的练习记录，之后又添上了新的一页。' if gap else ''


def _size(count, steps):
    return 1 + sum(count >= step for step in steps)


def _season_beats(payload, number, first, end, now, origin_at):
    if number == 0:
        start = week_start(payload['weeks'][0][0] if payload['weeks'] else min(origin_at, end - 1))
    else:
        start = first
    known = {week: (records, charts) for week, records, charts in payload['weeks']}
    beats = []
    for week in range(start, end, WEEK):
        records, charts = known.get(week, (0, 0))
        text = f"{datetime.fromtimestamp(week, SHANGHAI):%m.%d} 周 {charts} 张谱面" if records else ''
        beats.append(pages.Beat('', _size(charts, (3, 6)) if records else 0, week > now, text))
    return tuple(beats[-20:])  # the prologue has no fixed length; its lane shows the closing weeks


def _year_beats(payload, first, end):
    known = dict(payload['months'])
    if not known:
        return ()
    low, high = month_of(first), month_of(end - 1)
    beats = []
    for index in range(low, high + 1):
        year, month = divmod(index, 12)
        count = known.get(index, 0)
        label = f'{month + 1}月'
        text = f'{year}年{label} {count} 条' if count or index in (low, high) else ''
        beats.append(pages.Beat(label, _size(count, (6, 15)) if count else 0, False, text, year))
    return tuple(beats)


def _revised(view):
    return (f"{_date(view['updated'])} 补进了晚到的练习记录" if view.get('revision', 1) > 1 and view.get('updated') else '')


HOME = ('返回主页', 'makina')
COMPARE = ('成长对照', 'makina 成长对照')
PRACTICE_CHOICES = (('自主练习', 'makina 自主练习'), ('查看推荐', '推荐歌曲'))


def _unavailable(title, lead, body, controls):
    return pages.Notice(title, lead, body, controls)


def _can_share_season(view):
    """A keepsake is available for a finished numbered chapter with a practice record."""
    return bool(0 < view['number'] < view['current'] and view['payload'] and view['payload']['records'])


def _project_season(view, catalog):
    number, current = view['number'], view['current']
    first, end = season_bounds(number)
    if view['payload'] is None:
        if number > current:
            return _unavailable(season_name(number), '这一章还没有开始',
                                f'它从 {_date(first)} 开始。现在是{season_name(current)}。',
                                (('翻到这一章', 'makina 季度'), HOME))
        return _unavailable(season_name(number), '那时还没有我们的记录',
                            f"能确认的第一天是 {_date(view['origin'])}，故事从{season_name(view['first'])}开始。",
                            ((season_name(view['first']), _season_command(view['first'])), HOME))
    payload, running = view['payload'], number == current
    has_essay = bool(payload['records'] and not running)
    if view.get('essay'):
        back = (f'回到{season_name(number)}', _season_command(number))
        if not has_essay:
            return _unavailable(season_name(number), '这一章没有随笔', '有练习记录的一章收好以后，才会附上一篇。', (back, HOME))
        story = _essay(number)
        return pages.Essay(season_name(number), story.title, _period(first, end), story.paragraphs, (back, HOME))
    moments = _keepsakes(payload, catalog, view['memories'], first, end)
    theme, reason = _theme(payload, catalog, running and view['now'] < first + WEEK)
    shown_start = max(first, _midnight(_day(view['origin']))) if number in (0, view['first']) else first
    weeks, facts = len(payload['weeks']), []
    if payload['records']:
        span = f'{weeks} 周留下了练习记录' if weeks else ''
        if payload['loose']:
            facts.append('，'.join(filter(None, (span, f"另有 {payload['loose']} 条只能确认大致时间" if weeks else
                                                  f"{payload['loose']} 条记录只能确认大致时间"))) + '。')
        elif weeks > 1:
            facts.append(span + '。')
    if payload['goals'] > payload['records'] > 0:
        facts.append('一次练习可以同时达成几个目标。')
    if payload['crowns']:
        facts.append(f'新皇冠里，{_crown_text(payload)}。')
    if payload['directions'] and (len(payload['directions']) > 1 or not theme.startswith(payload['directions'][0][0])):
        facts.append('练过的专项：' + '、'.join(
            f'{label}（{seen} 周）' if seen else label for label, seen, _ in payload['directions'][:3]) + '。')
    facts.append(_gap_text(payload['gap']))
    controls = []
    if _can_share_season(view):
        controls.append(('分享纪念卡', f'makina 分享 季度 {number}'))
    if has_essay:
        controls.append(('读随笔', _season_command(number) + ' 随笔'))
    if number > view['first']:
        controls.append(('上一章', _season_command(number - 1)))
    if number < current:
        controls.append(('下一章', _season_command(number + 1)))
    if moments:
        controls.append(('个人回忆', 'makina 个人回忆'))
    controls.extend((COMPARE,) if payload['records'] else PRACTICE_CHOICES)
    controls += [('周年', 'makina 周年'), HOME]
    if payload['records']:
        empty = ''
    elif running:
        empty = '这一章还没有留下练习记录。哪天想练，挑一首喜欢的就好。'
    else:
        empty = '这一章没有留下练习记录。前后的章节都在，随时可以翻回去。'
    status = (f'进行中 · 第 {(view["now"] - first) // WEEK + 1} 周' if running and number else
              '进行中' if running else '已收好')
    known = tuple(line[0] + '。' for item in view.get('habits', ()) if (line := habits.describe(item, catalog)))
    return pages.Season(season_name(number), theme, reason, _period(shown_start, end), status, running,
                        _season_beats(payload, number, first, end, view['now'], view['origin']), _figures(payload),
                        _favorite(payload, catalog), moments, _strides(payload, catalog, moments),
                        tuple(filter(None, facts)), known[:1], view['voice'], empty, _revised(view),
                        _date(end - 1), tuple(controls))


_ORIGINS = dict(delivery='那天，第一份推荐送到了你手里。', visit='那天，你第一次翻开这里。',
                record='从那天起，这里开始留下记录。')


def _origin_text(start):
    if start['missing']:
        return f"更早的起点没有留下完整记录。能确认的最早一天，是 {_date(start['at'])}。"
    return f"{_date(start['at'])}，是我们能确认的最早一天。{_ORIGINS[start['kind']]}"


def _project_year(view, catalog):
    if view['payload'] is None:
        if view['number'] > view['years'] and view['years'] >= 0 and view['number']:
            day = year_bounds(view['origin'], view['number'])[1] if view['number'] < 1000 else None
            return _unavailable(f"第 {view['number']} 年的信", '这封信还没到写的时候',
                                f'日期会是 {_date(day)}。' if day else '', (('周年', 'makina 周年'), HOME))
        if 'early' not in view:
            return _unavailable('周年信', '还没有可以确认的第一天', '有了第一条记录，就从那天算起。', (*PRACTICE_CHOICES, HOME))
        day = year_bounds(view['origin'], 1)[1]
        start = view['start']
        first = _keepsake(view['early']['first'], catalog)
        days = f"到今天是第 {view['days'] + 1} 天。" if view['days'] else '就是今天。'
        return pages.Beginning('最初的一页', _origin_text(dict(at=start.at, kind=start.kind, missing=start.missing)) + days,
                               first, f'第一封周年信会写在 {_date(day)}。',
                               (('这一章', 'makina 季度'), COMPARE, ('共同经历', 'makina 共同经历'),
                                *(() if first else PRACTICE_CHOICES), HOME))
    payload, number = view['payload'], view['number']
    first, end = year_bounds(view['origin'], number)
    moments = _keepsakes(payload, catalog, view['memories'], first, end)
    opening, body, private, weeks = [], [], [], len(payload['weeks'])
    if number == 1 or payload['origin']['missing']:
        opening.append(_origin_text(payload['origin']))
    else:
        opening.append(f"从 {_date(view['origin'])} 算起，这是第 {number} 封周年信。")
    if not payload['records']:
        body.append('这一年没有找到练习记录，这封信就写得短一些。')
    elif payload['records'] <= 3:
        body.append(f"这一年留下了 {payload['records']} 条练习记录。")
    else:
        when = f'这一年有 {weeks} 周留下了练习记录，' if weeks else '这一年的练习记录'
        body.append(f"{when}一共 {payload['records']} 条，走过 {payload['charts']} 张谱面。")
        undated = payload['records'] - sum(count for _, count in payload['months'])
        if undated:
            body.append(f'其中 {undated} 条记录还不能确定月份。')
        # Keep the prior opening on already delivered letters without a selection of excerpts.
        if 'excerpt_count' in payload and payload['bests']:
            body.append(f"有 {payload['bests']} 张谱面刷新了个人最佳。")
        earliest = unpack(payload['first']) if payload['first'] else None
        if earliest and earliest.occurred_at and earliest.occurred_at - first > 60 * 86400:
            private.append(f'其中最早有日期的一条在 {_date(earliest.occurred_at)}。')
        if payload['crowns']:
            body.append(f'新添的皇冠有{_crown_text(payload)}。')
        favorite = payload['favorite']
        song = catalog.get(favorite['chart']) if favorite else None
        if song and favorite['weeks'] > 1:
            body.append(f"{_title(song)}在 {favorite['weeks']} 周里都出现过，是这一年常练的谱面之一。")
    private.append(_gap_text(payload['gap']))
    # A gold upgrade this year can belong to a target first reached last year.
    progress = (f"达成推荐目标 {payload['goals']} 项" if payload['goals'] else '',
                f"拿到金合格 {payload['golds']} 项" if payload['golds'] else '')
    if any(progress):
        body.append('，'.join(filter(None, progress)) + '。')
    sheet = payload.get('sheet')
    if (sheet and number == 1 and first <= sheet['at'] < end
            and 0 < sheet['reached'] <= payload['goals']):
        body.append(f"第一份推荐里有 {sheet['goals']} 项目标，这一年达成了其中 {sheet['reached']} 项。")
    controls = [COMPARE] if payload['records'] else []
    if payload['records'] and number == view['years']:
        controls.append(('分享周年卡', 'makina 分享 周年'))
    if number > 1:
        controls.append(('上一封', f'makina 周年 {number - 1}'))
    if number < view['years']:
        controls.append(('下一封', f'makina 周年 {number + 1}'))
    controls += [('个人回忆', 'makina 个人回忆')] if moments else []
    controls += [('季度章节', 'makina 季度'), HOME] if payload['records'] else [*PRACTICE_CHOICES, HOME]
    if payload['records']:
        closing = _long_text('letter/anniversary', number - 1) or ('谢谢你留下的每一拍。下一年，也按你喜欢的节奏来。',)
    else:
        closing = ('下一年，也按你喜欢的节奏来。',)
    return pages.Letter(f'{number} 周年', _period(first, end), _date(end), tuple(opening), tuple(filter(None, body)),
                        tuple(filter(None, private)), _year_beats(payload, first, end) if payload['records'] > 3 else (),
                        moments, _strides(payload, catalog, moments), view['voice'], closing, _revised(view),
                        tuple(controls))


def _habit_lines(known, catalog):
    return tuple(line for item in known.items if (line := habits.describe(item, catalog)))


def _project_compare(view, catalog):
    known = view['habits']
    rows = tuple(_comparison(row, catalog) for row in view['rows'] if row['chart'] in catalog)
    pages_total = max(1, -(-view['total'] // COMPARE_SIZE))
    links = []
    if view['page'] > 1:
        links.append(('上一页', f"makina 成长对照 {min(view['page'] - 1, pages_total)}"))
    if view['page'] < pages_total:
        links.append(('下一页', f"makina 成长对照 {view['page'] + 1}"))
    sheet = view['sheet']
    origin_line = (f"第一份推荐 · {_date(sheet['at'])} 送达，{sheet['goals']} 项目标"
                   + (f"已达成 {sheet['reached']} 项" if sheet['reached'] else '')
                   if sheet and view['page'] == 1 else '')
    if rows:
        heading = f"{view['total']} 张谱面有可以对照的变化 · 第 {view['page']}/{pages_total} 页"
        empty = ('', '')
    elif view['total']:
        heading, empty = '', ('这一页没有内容', '翻回前面看看吧。')
    elif view['tracked']:
        heading, empty = '', ('起点已经记好了', f"{view['tracked']} 张谱面留有开始时的成绩。更新成绩后有了变化，就能放在这里对照。")
    elif view.get('has_history'):
        heading, empty = '', ('还没有可以对照的谱面', BINDING_SCOPE)
    else:
        heading, empty = '', ('还没有可以对照的谱面', '选喜欢的谱面练一练。更新成绩后，能核实的进步会记在这里。')
    toggle = ('关闭习惯提示', 'makina 习惯提示 关') if known.enabled else ('打开习惯提示', 'makina 习惯提示 开')
    controls = (*links, *(() if rows else PRACTICE_CHOICES), ('季度章节', 'makina 季度'), ('周年', 'makina 周年'),
                toggle, HOME)
    return pages.Comparison(heading, origin_line, rows, _habit_lines(known, catalog) if view['page'] == 1 else (),
                            view.get('voice', ''), empty, controls)


def _comparison(row, catalog):
    stages = ('无皇冠', '通关', '全连', '全良')
    changes = []
    if row['crowns'] and row['crowns'][0] != row['crowns'][1]:
        changes.append(f"皇冠 {stages[row['crowns'][0]]} → {stages[row['crowns'][1]]}")
    if row['badges'] and row['badges'][0] != row['badges'][1]:
        old, new = (BADGES.get(badge, '无徽章') for badge in row['badges'])
        changes.append(f'徽章 {old} → {new}')
    if row['plays']:
        changes.append(f"游玩次数 +{row['plays']}")
    return pages.Pair(catalog[row['chart']], _date(row['started']), row['before'], _date(row['synced']), row['after'],
                      tuple(changes))


def _project_habits(view, catalog):
    known, lines = view['habits'], _habit_lines(view['habits'], catalog)
    if not known.enabled:
        lead = '习惯提示已关闭'
        body = '最近四周的习惯提示已隐藏。成绩、目标和回忆都照常保留。'
        toggle = ('打开习惯提示', 'makina 习惯提示 开')
    else:
        lead = '习惯提示已打开'
        body = ('我看了本周和前三周的练习记录，还有打开回忆类页面的次数。' if lines else
                '最近四周的记录还不够多，暂时没有可以提起的习惯。')
        toggle = ('关闭习惯提示', 'makina 习惯提示 关')
    return pages.HabitPage(lead, body, lines, (toggle, COMPARE, ('练习偏好', 'makina 偏好'), HOME))


def project(data, state, catalog):
    return dict(season=_project_season, year=_project_year, compare=_project_compare,
                habits=_project_habits)[data['kind']](data, catalog)


render = pages.render


def share_card(conn, grant, kind, number, now):
    """The keepsake as a picture for others: no account, no memory numbers, no gaps and no controls."""
    catalog = grant.display_charts
    if kind == '季度':
        current = season_at(now)
        view = _season_view(conn, grant, current - 1 if number is None and current else number, now, links=False)
        if not _can_share_season(view):
            return None
        view = _speak_season(None, dict(view, payload=dict(view['payload'], gap=None), revision=1))
    elif kind == '周年':
        view = _year_view(conn, grant, number, now, links=False)
        if not view['payload'] or not view['payload']['records']:
            return None
        view = _speak_year(None, dict(view, payload=dict(view['payload'], gap=None), revision=1), catalog)
    else:
        return None
    card = replace(project(view, None, catalog), controls=(), shared=True)
    if kind == '季度':
        return card
    # An anniversary period belongs on a keepsake. First-page visits and delivery history stay in the letter.
    return replace(card, opening=(), private=(), closing=('下一年，也按喜欢的节奏来。',))


share_draw, share_panels = pages.share_draw, pages.share_panels
