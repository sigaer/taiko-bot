"""Letters, the monthly review and the next-session list: display values, transcript and pictures."""
from dataclasses import dataclass
from datetime import datetime

from taiko_bot import goal_levels
from ..release_calendar import ANCHOR, STARTS
from ..reward_weeks import SHANGHAI
from . import collection, copy, letter_lines, parts
from .canvas import (BODY, CARD, CORAL, CORAL_INK, CORAL_TINT, INK, INNER, MARGIN, MINT, MUTED, NEUTRAL, RULE, SAND_INK,
                     SAND_TINT, TEAL, TEAL_SOFT, TRACK, WIDTH)
from .keepsakes import KeepsakeCard
from .models import Card, Panel, RenderedReply

X, RIGHT, ROOM = MARGIN + 44, WIDTH - MARGIN - 44, INNER - 88
LIST = ('练习清单', 'makina 清单')
LETTERS = ('回信', 'makina 回信')
MONTHLY = ('月报', 'makina 月报')
RECOMMEND = ('查看推荐', '推荐歌曲')
SELF = ('自主练习', 'makina 自主练习')
QUIET = '想敲的时候，挑一首喜欢的就好。'
CROWNS = {'clear': '通关', 'full_combo': '全连', 'dondaful_combo': '全良'}
WAYS = {'score_growth': '成绩提升', 'specialist': '专项', 'crown': '皇冠', 'discovery': '新谱'}
ROLES = {'warmup': '热身', 'continue': '延续', 'challenge': '挑战', 'free': '自选'}


@dataclass(frozen=True, slots=True)
class NextDisplay:
    chart: str
    note: str
    action: tuple[str, str] | None


@dataclass(frozen=True, slots=True)
class LetterDisplay:
    title: str
    period: str
    greeting: str
    paragraphs: tuple[str, ...]
    next: tuple[NextDisplay, ...]
    closing: str
    signed: str
    notes: tuple[str, ...]
    postmark: str
    controls: tuple[tuple[str, str], ...]
    enclosure: tuple[str, tuple[str, ...]] | None = None


@dataclass(frozen=True, slots=True)
class PageDisplay:
    """A month: figures first, then what stands behind them."""
    title: str
    period: str
    opening: str
    figures: tuple[tuple[str, str, str], ...]
    bars: tuple[tuple[str, int], ...]
    sections: tuple[tuple[str, tuple[tuple[str, str], ...]], ...]
    closing: str
    notes: tuple[str, ...]
    controls: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class ItemDisplay:
    number: str
    role: str
    chart: str
    goal: str
    feedback: str
    tone: str  # 'done', 'new', 'open' or 'gone'


@dataclass(frozen=True, slots=True)
class ListDisplay:
    title: str
    message: str
    line: str
    items: tuple[ItemDisplay, ...]
    help: tuple[str, ...]
    controls: tuple[tuple[str, str], ...]


# Words shared by both kinds of review

def _day(stamp):
    day = datetime.fromtimestamp(stamp, SHANGHAI)
    return f'{day.month}月{day.day}日'


def _dot(stamp):
    return datetime.fromtimestamp(stamp, SHANGHAI).strftime('%m.%d')


def _song(chart, catalog, *, meta=False):
    found = catalog.get(chart)
    if not found or not found.name:
        return '一首已经不在曲库里的歌'
    return f'《{found.name}》' + (f'（{parts.meta(found)}）' if meta else '')


def _line(chart, catalog):
    found = catalog.get(chart)
    return copy.chart_line(found) if found else '这首歌已经不在曲库里'


def _when(item):
    if item['at']:
        return _day(item['at'])
    if item['lower'] and item['upper']:
        first, last = _day(item['lower']), _day(item['upper'])
        return first if first == last else f'{first}到{last}之间'
    return '这段时间'


def _what(item):
    said = []
    if item['first']:
        said.append('第一次游玩')
    if item['crown']:
        said.append(f"拿到{CROWNS[item['crown']]}皇冠")
    if item['goal'] or item['gold']:
        level = goal_levels.LABELS[item['level']]
        said.append(f'{level}目标' + ('拿到金合格' if item['gold'] else '达成'))
    if item['pb']:
        before, after = item['pb']
        said.append(f'个人最佳从 {before:,} 到 {after:,} 分，多了 {after - before:,} 分')
    text = '，'.join(said) or '记下了新的练习'
    if item['days']:
        text += f"。从收到目标到达成，至少隔了 {item['days']} 天"
    return text


def _reached(counts):
    said = [f"达成了 {counts['goals']} 个目标"] if counts['goals'] else []
    if counts['golds']:
        said.append(f"拿到 {counts['golds']} 个金合格")
    return '，'.join(said) + '。' if said else ''


def _unsure(count, unit):
    edge = '周一' if unit == '周' else '月初或月末'
    return (f'还有 {count} 张谱面的新记录，时间刚好跨过了{edge}。我分不清它们属于哪一{unit}，就没有算进来。' if count else '')


def _notes(body, unit, catalog):
    result = []
    notes = body['notes'][-3:]
    summary = unit == '周' and len(body['notes']) > len(notes)
    if summary:
        total = body['total']
        result.append(f"算上补记，这周共练了 {total['charts']} 张不同的谱面。" + _reached(total)
                      + _unsure(total['unsure'], unit) + '下面是最近两条补记。')
        notes = notes[-2:]
    for note in notes:
        if note.get('checked'):
            result.append(f"{_day(note['at'])}补记 · 这次能核对当时的成绩了，我把变化也记了下来。")
            continue
        if note.get('revised'):
            result.append(f"{_day(note['at'])}修订 · 对过补齐的成绩后，我更新了这一{unit}能确认的记录。")
            continue
        said = []
        if note['plays']:
            said.append(f"又收到这一{unit}的 {note['plays']} 条游玩记录")
        gains = [f'{name} +{note[key]}' for key, name in (('charts', '谱面'), ('goals', '达成目标'), ('golds', '金合格'))
                 if note[key] > 0]
        if gains:
            said.append('、'.join(gains))
        if note['unsure'] > 0:
            said.append(f"另有 {note['unsure']} 张谱面的时间分不清属于哪一{unit}")
        text = f"{_day(note['at'])}补记 · " + ('，'.join(said) or f'这一{unit}的记录更完整了') + '。'
        if note['moment']:
            if summary:
                text += '\n'
            text += f"{_song(note['moment']['chart'], catalog)}：{_what(note['moment'])}。"
        result.append(text)
    return tuple(result)


def _turns(data, page, unit):
    return tuple(link for link in (
        (f'上一{unit}', f"makina {page} {data['older']}") if data['older'] else None,
        (f'下一{unit}', f"makina {page} {data['newer']}") if data['newer'] else None) if link)


# Projections. Only these see catalog keys.

def _missing(data):
    week = data['kind'] == 'week'
    title, page = ('真希奈的回信', '回信') if week else ('真希奈的月报', '月报')
    if data['outcome'] == 'all_read':
        words = ('暂时没有未读回信。',)
        links = (('回忆相册', 'makina 回忆相册'), LETTERS, collection.HOME)
    elif data['outcome'] == 'missing':
        words = (f"还没有这么多封，现在一共有 {data['count']} 封。" if week else
                 f"还没有这么多份，现在一共有 {data['count']} 份。",)
        links = ((f'打开最近一{"封" if week else "份"}', f'makina {page}'), LIST, collection.HOME)
    else:
        words = (('第一封信还没有写。', '等这一周过完，下周一以后再打开这里，我把这周的练习写给你。') if week else
                 ('第一份月报还没有写。', '等这个月过完，下个月再打开这里就能看到。'))
        links = (SELF if data.get('now', 0) >= ANCHOR else RECOMMEND, LIST, collection.HOME)
    return LetterDisplay(title, '', '', words, (), '', '真希奈', (), '', links)


def _week(data, catalog):
    body, counts = data['body'], data['body']['counts']
    period = f"{_day(data['start'])} 至 {_day(data['end'] - 1)}"
    words, moment = [body['opening']], next(iter(body['moments']), None)
    if counts['charts']:
        only = body['played'][0] if counts['charts'] == 1 and body['played'] else None
        lead = (f'这一周，我们留下了{_song(only, catalog, meta=not moment)}的练习。' if only else
                f"这一周，我们一起练了 {counts['charts']} 张不同的谱面。")
        if only and body.get('independent'):
            lead = f'这一周，我们留下了{_song(only, catalog, meta=not moment)}的自主练习记录。'
        elif body.get('independent') == counts['charts']:
            lead = f"这周练过的 {counts['charts']} 张谱都留下了自主练习记录。"
        elif body.get('independent'):
            lead = f"这周练过 {counts['charts']} 张不同的谱面，其中有 {body['independent']} 张是自主练习。"
        words.append(lead + _reached(counts))
        if moment:
            name = _song(moment['chart'], catalog, meta=True)
            words.append(f'最想记住的，是{_when(moment)}的{name}。{_what(moment)}。' if not only else
                         f'{_when(moment)}，{_what(moment)}。')
        elif not only and body['played']:
            words.append('翻回去看，这几页写着' + '、'.join(_song(chart, catalog) for chart in body['played']) + '。')
    elif counts['unsure']:
        words.append('这一周还没有能确定日期的练习记录，信就先写到这里。')
    else:
        # Her opening for a quiet week already says there is no new record.
        words.append(('以前的信都还在，想翻就翻。' if data.get('older') else '') + QUIET)
    words.append(_unsure(counts['unsure'], '周'))
    rows, links = [], []
    for number, item in enumerate(body['next'], 1):
        play = item.get('play')
        state = data['targets'].get(f'p{play}' if play else item['target'], 'gone')
        if play:
            note = '自主练习 · 这一周练过的谱面'
            command = f'makina 加入清单 自主 {play}'
        else:
            note = '推荐目标 · ' + (f"写信时离{item['line']}还差 {item['gap']:,} 分" if item['gap'] else
                                  {'warmup': '用来热身', 'continue': '接着上次的目标', 'challenge': '想挑战时再试'}[item['role']])
            command = f"makina 加入清单 目标 {item['target']}"
        note += {'open': '', 'listed': ' · 已在清单里', 'done': ' · 后来已经达成', 'gone': ' · 现在不能加入清单'}[state]
        action = (f'加入第 {number} 首', command) if state == 'open' else None
        rows.append(NextDisplay(_line(item['chart'], catalog), note, action))
        links.append(action)
    share = ('分享这一周', f"makina 分享 回信 {data['number']}") if body['total']['charts'] else None
    controls = tuple(filter(None, (*links, LIST, *_turns(data, '回信', '封'), share,
                                   SELF if data.get('now', 0) >= ANCHOR else None, RECOMMEND,
                                   ('回忆相册', 'makina 回忆相册'), collection.HOME)))
    if len(controls) < 10:
        controls = (*controls[:-1], MONTHLY, collection.HOME)
    story = data['story']
    name = data['nickname']
    return LetterDisplay('真希奈的回信', period, (name if name else '给你') + '：', tuple(filter(None, words)), tuple(rows),
                         body['closing'], '真希奈 · ' + _day(data['written']), _notes(body, '周', catalog),
                         _dot(data['written']), tuple(filter(None, controls)),
                         (story.title, story.paragraphs) if story else None)


def _month(data, catalog):
    body, total = data['body'], data['body']['total']
    start = datetime.fromtimestamp(data['start'], SHANGHAI)
    title = f'{start.month} 月月报'
    period = f"{start.year}年 · {_day(data['start'])} 至 {_day(data['end'] - 1)}"
    turns = (*_turns(data, '月报', '份'), LETTERS, LIST, SELF if data.get('now', 0) >= ANCHOR else RECOMMEND, collection.HOME)
    unsure = tuple(filter(None, (_unsure(total['unsure'], '月'),)))
    notes = _notes(body, '月', catalog)
    if not total['charts']:
        words = ('这个月没有能确定日期的练习记录。' if total['unsure'] else '这个月没有新的练习记录。')
        closing = '以前的月报还在，往前翻就能看。' if data.get('older') else QUIET
        return PageDisplay(title, period, words + closing, (), (), (), '', (*unsure, *notes), turns)
    enough = total['charts'] >= data['enough'] and sum(bool(count) for _, count in body['bars']) > 1
    figures = (('不同谱面', str(total['charts']), '张'), ('达成目标', str(total['goals']), '个'),
               ('金合格', str(total['golds']), '个'))
    sections = []
    if body.get('independent'):
        sections.append(('自主练习', ((f"这个月有 {body['independent']} 张谱面留下了自主练习记录。", '已计入不同谱面。'),)))
    if body['changes']:
        sections.append(('同一张谱的变化', tuple(
            (_line(chart, catalog), f'{before:,} → {after:,} 分 · 多了 {after - before:,} 分')
            for chart, before, after in body['changes'])))
    if body['frequent']:
        sections.append(('常回来的谱面', tuple((_line(chart, catalog), f'{count} 次新记录')
                                               for chart, count in body['frequent'])))
    if body['crowns']:
        sections.append(('新的皇冠', ((' · '.join(f'{CROWNS[kind]} {body["crowns"][kind]} 张'
                                                 for kind in reversed(CROWNS) if kind in body['crowns']), ''),)))
    trend = []
    if enough:
        if body['ways']:
            ways = ' · '.join(f'{name} {body["ways"][way]} 张' for way, name in WAYS.items() if way in body['ways'])
            trend.append((ways, '练习方向，同一张谱可以算进几类'))
        if data['previous'] is not None and data['previous'] >= data['enough']:
            trend.append((f"上个月 {data['previous']} 张，这个月 {total['charts']} 张", '不同谱面'))
    if trend:
        sections.append(('练习走向', tuple(trend)))
    links = []
    if body['moments']:
        rows = []
        for item in sorted(body['moments'], key=lambda item: item['at'] or item['lower'] or 0):
            number = item.get('number') or next(
                (data['memories'][key] for key in item['keys'] if key in data['memories']), None)
            if number:
                links.append((f'翻开第{len(links) + 1}张回忆', f'makina 回忆卡 {number}'))
            rows.append((_line(item['chart'], catalog), f'{_when(item)} · ' + (
                f"{item['title']}。{item['text']}" if 'title' in item else _what(item))))
        sections.append(('想留下的瞬间', tuple(rows)))
    bars = tuple((_dot(at), count) for at, count in body['bars']) if enough else ()
    if not enough:
        unsure = ('这个月的记录还不多，这里只列出确认过的事实。', *unsure)
    return PageDisplay(title, period, body['opening'], figures, bars, tuple(sections), body['closing'],
                       (*unsure, *notes), (*links, *turns))


def share(start, end, body, catalog, frame):
    moment = next(iter(body['moments']), None)
    song = catalog.get(moment['chart']) if moment else None
    total = body['total']
    return KeepsakeCard('letter', '回信', '这一周的练习', song.name if song else '', parts.meta(song) if song else '',
                        f'{_day(start)} 至 {_day(end - 1)}', '', _what(moment) if song else '',
                        '\n'.join(filter(None, (f"练习 {total['charts']} 张不同的谱面", _reached(total).rstrip('。')))),
                        (), '', frame)


def project_review(data, catalog):
    if 'body' not in data:
        return _missing(data)
    return _week(data, catalog) if data['kind'] == 'week' else _month(data, catalog)


_GONE = {'shelf': '这首歌目前不能选，可以移出后换一首', 'goal': '这项目标现在不能继续，可以移出后换一首',
         'proof': '原记录目前不能选，可以从「自主练习」重选'}


def _feedback(row):
    outcome, gap = row['outcome'], row['gap']
    left = f'，离{gap[0]}还差 {gap[1]:,} 分' if gap else ''
    gain = row.get('gain')
    prefix = '最佳至少多了' if row.get('limited') else '最佳多了'
    better = f'{prefix} {gain:,} 分' if gain else ''
    if outcome == 'gold':
        return '拿到金合格' + (f'，{better}' if better else ''), 'done'
    if outcome == 'reached':
        return '目标达成' + (f'，{better}' if better else '') + left, 'done'
    if outcome == 'earlier':
        return ('这项目标已经达成，说不准是加入前还是加入后打的' if row['unsure'] else
                '补到了更早的成绩，这项目标已经达成'), 'done'
    if row['gone'] and not outcome:
        return _GONE[row['gone']], 'gone'
    if outcome == 'unsure':
        return '有新成绩，说不准是加入前还是加入后打的', 'open'
    if outcome:
        same = row.get('unchanged')
        text = better or (f'有新的游玩记录，最佳还是 {same:,} 分' if same and same == row['best'] else '有新的游玩记录')
        return text + left, 'done' if outcome == 'done' else 'new'
    return '加入清单后还没有新成绩', 'open'


def _goal(row):
    from ..display_projection import _goal as goal_text
    said = row['outcome'] in ('done', 'played') and row.get('unchanged') == row['best']
    best = f"当前最佳 {row['best']:,} 分" if row['best'] and not said else ''
    if not row['spec']:
        return ' · '.join(filter(None, ('自主练习' if row.get('play') else '自由练习', best)))
    text = goal_text(row['spec'])[0]
    if row['passed'] and row['outcome'] not in ('reached', 'gold', 'earlier'):
        text += ' · 已达成，接着争取金合格'
    if best and row['gap'] and not row['outcome']:  # with a new result, the feedback says what is left
        best += f" · 离{row['gap'][0]}还差 {row['gap'][1]:,} 分"
    return '\n'.join(filter(None, (text, best)))


def project_self(data, catalog):
    rows, label, nav = collection.paginate(data['rows'], data['self_page'], 3, '自主练习')
    if not data['active']:
        return ListDisplay('自主练习', f'{STARTS} 起，练喜欢的歌也能和我一起成长。', '', (),
                           ('现在可以先看看已有的推荐目标。',), (RECOMMEND, LIST, collection.HOME))
    update = data['update']
    if not update:
        return ListDisplay('自主练习', '当前成绩来源还不能核实新练习。', '', (), (),
                           (('查看帮助', 'makina 帮助'), collection.HOME))
    links, items = [], []
    for number, row in enumerate(rows, 1):
        reasons = [datetime.fromtimestamp(row['at'], SHANGHAI).strftime('%Y.%m.%d')] if row.get('at') else []
        if row['repeated']:
            reasons.append('多次练过这张谱')
        if row['pb']:
            reasons.append(f"个人最佳提高了 {row['pb']:,} 分")
        if row['crown']:
            reasons.append(f"拿到{CROWNS[row['crown']]}皇冠")
        if row['first']:
            reasons.append('第一次游玩')
        title = '自主练习' if row['independent'] else '练过的歌'
        items.append(ItemDisplay('', f'第 {number} 首', _line(row['chart'], catalog),
                                 ' · '.join((title, *reasons)), '已在清单里' if row['listed'] else '',
                                 'done' if row['listed'] else 'open'))
        if not row['listed']:
            links.append((f'加入第 {number} 首', f"makina 加入清单 自主 {row['play']}"))
    if links:
        line = '从最近的记录里挑一首还想练的，放进练习清单吧。'
    elif items:
        line = '这页的歌都在清单里了。打开「练习清单」就能看到。'
    else:
        line = '想练的歌都可以选。下次玩完更新成绩，再来看看新记录吧。'
    history = copy.BINDING_SCOPE if data.get('has_history') else '以前的成绩只作起点。'
    help_lines = ('加入清单只记选曲，原来的目标和奖励不变。' if items else history,
                  '每周前 12 张有效谱面有基础名额。满了也会继续记录新进步。',
                  '达成推荐目标另有奖励。')
    return ListDisplay('自主练习', line, label if len(data['rows']) > 3 else '', tuple(items), help_lines,
                       (*links, *nav, LIST, ('更新成绩', update), ('适用目标', 'makina 适用目标'), collection.HOME))


def _message(outcome, count):
    code, _, number = outcome.partition('/')
    return {'added': '加好了，已放进练习清单。', 'already': '它已经在清单里了。',
            'changed': '已换成这个目标。', 'arranged': '清单排好了。',
            'renewed': '重新选好了，从这次选曲开始记录。',
            'reserved': '这首还留着原目标。想改成自选，先把这一项移出清单吧。',
            'full': f'清单已经有 {count} 项。先移出一项，再加新的。', 'missing': '没有找到这一项，请再打开清单看看。',
            'gone': '这张谱面现在不能选，换一首吧。', 'finished': '这项目标已经拿到金合格，换一项吧。',
            'none': '暂时没有适合这样练的推荐目标。也可以自己选歌。', 'absent': '这一项已经不在清单里。',
            'removed': '移出来了，原来的目标和进度都还在。', 'first': '这首放到最前面了。',
            'kept': '没完成的留到下次，已完成的收起来了。', 'cleared': '清单已经清空，原来的目标和进度都还在。'}.get(code, '')


def project_list(data, catalog):
    rows, items = data['rows'], []
    own = (SELF,) if data.get('now', 0) >= ANCHOR else ()
    for row in rows:
        feedback, tone = _feedback(row)
        if row['gone']:
            title = '原推荐目标' if row['target'] else '自选曲目'
            items.append(ItemDisplay(str(row['number']), '暂不可用', title, '', feedback, tone))
            continue
        role = '长期挑战' if row.get('distant') else ROLES[row['role']]
        items.append(ItemDisplay(str(row['number']), role, _line(row['chart'], catalog), _goal(row), feedback, tone))
    message = _message(data['outcome'], len(rows))
    adds = tuple((f'加{name}', f'makina 加入清单 {name}') for name in ('热身', '延续', '挑战'))
    if not rows:
        for role in ('warmup', 'continue', 'challenge'):
            if role in data['preview']:
                choice = data['preview'][role]
                goal = _goal(dict(spec=choice.spec, passed=choice.passed, outcome='', best=choice.score,
                                  gap=(('金合格线' if choice.passed else '普通目标'), choice.gap) if choice.gap else None))
                items.append(ItemDisplay('', ROLES[role], _line(choice.chart, catalog), goal, '', 'open'))
        links = ((('按这个排好', 'makina 加入清单 推荐'), *(add for add, role in zip(adds, ROLES) if role in data['preview']))
                 if items else ())
        if items:
            preview = '这几首是候选' if len(items) > 1 else '这首是候选'
            message = '\n'.join(filter(None, (message, preview + '，还没有加入清单。')))
        help_lines = (('只选一首也很好。',) if items else
                      ('暂时没有合适的推荐目标。', '从「自主练习」里选一首练过的歌，也可以放进清单。' if own else '想找目标可以再看一批推荐。'))
        return ListDisplay('练习清单', message, data.get('line', ''), tuple(items), help_lines,
                           (*links, *own, ('适用目标', 'makina 适用目标'), RECOMMEND, LETTERS, collection.HOME))
    tones = [item.tone for item in items]
    links = []
    first_gone = next((item for item in items if item.tone == 'gone'), None)
    if first_gone:
        links.append((f'移出第{items.index(first_gone) + 1}首', f'makina 移出清单 {first_gone.number}'))
    if 'done' in tones or 'new' in tones:
        links.append(('没完成的留到下次', 'makina 延续清单'))
    held = {row['role'] for row, item in zip(rows, items) if item.tone in ('open', 'new')}
    if len(rows) < 8:
        links += [add for add, role in zip(adds, ROLES) if role not in held]
    movable = next((item for item in reversed(items[1:]) if item.tone in ('open', 'new')), None)
    if movable:
        links.append((f'置顶第{items.index(movable) + 1}首', f'makina 清单上移 {movable.number}'))
    links += [('只结算已有成绩', 'makina 结算'), ('清空清单', 'makina 清空清单'), SELF if own else RECOMMEND, collection.HOME]
    help_lines = ('从上往下练就好，也可以把想先练的歌放到最前面。', '练完可回主页选择「更新并结算」。')
    return ListDisplay('练习清单', message, data.get('line', ''), tuple(items), help_lines, tuple(links))


# Transcript

def _tap(rows):
    names = '或'.join(f'「{row.action[0]}」' for row in rows if row.action)
    return f'选择{names}，放进练习清单。' if names else ''


def _transcript(data, confirm):
    if isinstance(data, LetterDisplay):
        lines = [data.greeting, *data.paragraphs]
        panels = [Panel('', '', '\n'.join(filter(None, lines)))]
        if data.next:
            panels.append(Panel('下次想试的话', '', '\n'.join(
                [f'{row.chart}\n{row.note}' for row in data.next] + ([_tap(data.next)] if _tap(data.next) else []))))
        panels.append(Panel('', '', '\n'.join(filter(None, (data.closing, data.signed)))))
        if data.notes:
            panels.append(Panel('', '', '\n'.join(data.notes)))
        if data.enclosure:
            panels.append(Panel(ENCLOSED, data.enclosure[0], '\n'.join(data.enclosure[1])))
        return Card(data.title, data.period, tuple(panels))
    if isinstance(data, PageDisplay):
        panels = [Panel('', '', data.opening)]
        if data.figures:
            panels.append(Panel('', '', ' · '.join(f'{name} {value} {unit}' for name, value, unit in data.figures)))
        if data.bars:
            panels.append(Panel(BARS, '', '\n'.join(
                [*(f'{label} 起 · {count} 张' for label, count in data.bars), BARS_NOTE])))
        panels += [Panel(name, '', '\n'.join('\n'.join(filter(None, row)) for row in rows)) for name, rows in data.sections]
        if data.closing:
            panels.append(Panel('', '', data.closing))
        if data.notes:
            panels.append(Panel('说明', '', '\n'.join(data.notes)))
        return Card(data.title, data.period, tuple(panels))
    head = CLEAR if confirm else '\n'.join(filter(None, (data.message, data.line)))
    panels = [Panel('', '', head)] if head else []
    panels += [Panel(' · '.join(filter(None, (item.role, item.number and f'第{pos}首'))), item.chart,
                     '\n'.join(filter(None, (item.goal, item.feedback)))) for pos, item in enumerate(data.items, 1)]
    if not confirm:
        panels.append(Panel('', '', '\n'.join(data.help)))
    return Card('清空清单' if confirm else data.title, '', tuple(panels))


ENCLOSED = '信封里还有一页'
BARS = '每周练过的不同谱面'
BARS_NOTE = '日期是每格的第一天。月初和月末只算这个月的部分。'
CLEAR = '要把清单清空吗？只会拿掉清单，原来的目标、成绩和奖励都不变。'


def render(screen):
    data = screen.feature
    confirm = screen.page == 'checklist_clear'
    controls = data.controls
    if confirm:
        controls = (('确认清空', 'makina 确认清空清单'), ('先留着', 'makina 清单'), collection.HOME)
    card = _transcript(data, confirm)
    return RenderedReply(card.transcript(), tuple(dict((link[1], link) for link in controls).values())[:10], card, '', screen)


# Pictures

PAPER, LINED = '#FFFDF7', '#EFE9DA'
STEP = 58


def _para(c, x, y, text, size, color, weight='medium', width=INNER, line=42):
    lines = letter_lines.wrap(c, text, size, weight, width)
    for index, value in enumerate(lines):
        c.text(x, y + index * line, value, size, color, weight, line=line)
    return len(lines) * line


def _chart(c, x, y, text, width, size=31, line=48):
    """Wrap the full title and keep the difficulty and stars together."""
    pieces = text.rsplit(' · ', 2)
    if len(pieces) < 3 or not pieces[-1].endswith('★') or c.measure(text, size, 'bold') <= width:
        return c.paragraph(x, y, text, size, INK, 'bold', width, line)
    title, difficulty, stars = pieces
    names = c.wrap(title, size, 'bold', width)
    suffix = f'{difficulty} · {stars}'
    if c.measure(names[-1] + ' · ' + suffix, size, 'bold') <= width:
        names[-1] += ' · ' + suffix
        suffix = ''
    for i, name in enumerate(names):
        c.text(x, y + i * line, name, size, INK, 'bold', line=line)
    if suffix:
        c.text(x, y + len(names) * line, suffix, size, TEAL, 'bold', line=line)
    return (len(names) + bool(suffix)) * line


def _written(c, y, text, size=33, color=INK, weight='medium'):
    """Handwriting sits on the ruled lines of the paper."""
    for line, actual in letter_lines.written_lines(c, text, size, weight, ROOM):
        c.rect(X, y + STEP - 4, ROOM, 2, LINED)
        c.text(X, y, line, actual, color, weight, line=STEP - 6)
        y += STEP
    return y


def _postmark(c, x, y, text):
    c.circle(x, y, 66, outline=CORAL, width=3)
    c.circle(x, y, 56, outline=CORAL, width=2)
    c.text(x, y - 34, '真希奈', 26, CORAL, 'bold', anchor='m', line=28)
    c.text(x, y - 8, text, 28, CORAL, 'heavy', anchor='m', line=36)
    for offset in (-16, 0, 16):
        c.rect(x - 184, y + offset - 1, 108, 3, CORAL_TINT, 1)


def _heading(c, title, period, reserved=0):
    parts.eyebrow(c, MARGIN, INNER - reserved)
    y = MARGIN + 40
    y += c.text(MARGIN, y, title, 58, INK, 'heavy', line=76)
    if period:
        y += c.text(MARGIN, y, period, 28, MUTED, line=42)
    return y


def _notes_card(c, y, notes):
    mark, top = len(c.ops), y
    y += 26
    for note in notes:
        y += _para(c, X, y, note, 27, BODY, width=ROOM) + 6
    y += 20
    parts.card(c, mark, top, y, 24, fill=MINT)
    return y


def _enclosed(c, y, title, paragraphs):
    mark, top = len(c.ops), y
    y += 34 + c.text(X, y + 34, ENCLOSED, 26, TEAL, 'bold', line=38)
    y += c.text(X, y, title, 40, INK, 'heavy', line=60) + 14
    for text in paragraphs:
        y += _para(c, X, y, text, 30, INK, width=ROOM, line=50) + 18
    y += 20
    c.ops.insert(mark, ('rect', MARGIN, top, WIDTH - MARGIN, y, 14, PAPER, LINED, 2))
    return y


def letter(c, screen):
    data = screen.feature
    y = _heading(c, data.title, data.period, 260) + 28
    if data.postmark:
        _postmark(c, WIDTH - MARGIN - 62, 116, data.postmark)
    mark, top = len(c.ops), y
    y += 40
    if data.greeting:
        y = _written(c, y, data.greeting, weight='bold')
    for text in data.paragraphs:
        y = _written(c, y, text)
    if data.next:
        y = _written(c, y + 18, '下次想试的话', 30, TEAL, 'bold') + 12
        for number, row in enumerate(data.next, 1):
            inner, start = len(c.ops), y
            y += 22
            c.circle(X + 48, y + 26, 24, TEAL)
            c.text(X + 48, y, str(number), 28, CARD, 'heavy', anchor='m', line=52)
            y += _chart(c, X + 92, y, row.chart, ROOM - 120)
            y += _para(c, X + 92, y, row.note, 27, BODY, width=ROOM - 120)
            y += 20
            c.ops.insert(inner, ('rect', X, start, RIGHT, y, 20, SAND_TINT, None, 0))
            y += 16
        if not c.clickable and (tap := _tap(data.next)):
            y += _para(c, X, y, tap, 26, TEAL, 'bold', ROOM, 40) + 12
    if data.closing:
        y = _written(c, y + 8, data.closing)
    portrait = parts.makina()
    y += 22
    c.circle(RIGHT - 48, y + 48, 50, MINT)
    if portrait is not None:
        c.image(RIGHT - 96, y, 96, 96, portrait, crop=(44, 6, 156, 118), circle=True)
    c.text(RIGHT - 118, y, data.signed, 30, TEAL, 'bold', anchor='r', line=96)
    y += 96 + 34
    c.ops.insert(mark, ('rect', MARGIN, top, WIDTH - MARGIN, y, 14, PAPER, LINED, 2))
    # The folded corner and a strip of tape make it paper, not a panel.
    c.rect(WIDTH / 2 - 84, top - 16, 168, 34, TRACK, 4)
    if data.notes:
        y = _notes_card(c, y + 24, data.notes)
    if data.enclosure:
        y = _enclosed(c, y + 28, *data.enclosure)
    return y + MARGIN


def _bars(c, y, bars):
    mark, top = len(c.ops), y
    y += 28
    c.text(X, y, BARS, 30, INK, 'bold', line=46)
    y += 66
    height, peak = 190, max(count for _, count in bars)
    slot = ROOM / len(bars)
    for index, (label, count) in enumerate(bars):
        center, tall = X + slot * (index + 0.5), height * count / peak
        if count:
            c.rect(center - 34, y + 40 + height - tall, 68, tall, TEAL if count == peak else TEAL_SOFT, 10)
        c.text(center, y + height - tall, str(count), 28, INK if count else MUTED, 'bold', anchor='m', line=38)
        c.text(center, y + 52 + height, label, 26, MUTED, anchor='m', line=36)
    c.rect(X, y + 40 + height, ROOM, 2, RULE)
    y += 96 + height
    y += c.text(X, y, BARS_NOTE, 26, MUTED, line=38) + 24
    parts.card(c, mark, top, y)
    return y


def month(c, screen):
    data = screen.feature
    if isinstance(data, LetterDisplay):  # nothing written yet
        return letter(c, screen)
    y = _heading(c, data.title, data.period) + 24
    y = parts.bubble(c, y, data.opening) + 28
    if data.figures:
        y = parts.tiles(c, y, data.figures) + 28
    if data.bars:
        y = _bars(c, y, data.bars) + 28
    for name, rows in data.sections:
        mark, top = len(c.ops), y
        y += 28 + c.text(X, y + 28, name, 30, TEAL, 'bold', line=46) + 6
        for index, (head, detail) in enumerate(rows):
            if index:
                c.rect(X, y + 8, ROOM, 2, RULE)
                y += 22
            y += _chart(c, X, y, head, ROOM)
            if detail:
                y += _para(c, X, y, detail, 27, BODY, width=ROOM)
        y += 26
        parts.card(c, mark, top, y)
        y += 20
    if data.closing:
        y += 8 + _para(c, MARGIN, y + 8, data.closing, 30, TEAL, 'bold', INNER, 46) + 12
    if data.notes:
        y = _notes_card(c, y + 8, data.notes)
    return y + MARGIN


_TONES = {'done': (TEAL, TRACK, 'check'), 'new': (SAND_INK, SAND_TINT, 'sparkle'), 'open': (BODY, NEUTRAL, None),
          'gone': (CORAL_INK, CORAL_TINT, None)}


def checklist(c, screen):
    data, confirm = screen.feature, screen.page == 'checklist_clear'
    y = _heading(c, '清空清单' if confirm else data.title, '') + 24
    line = CLEAR if confirm else '\n'.join(filter(None, (data.message, data.line)))
    if line:
        y = parts.bubble(c, y, line) + 28
    for pos, item in enumerate(data.items, 1):
        mark, top = len(c.ops), y
        color, fill, icon = _TONES[item.tone]
        y += 28
        side = c.pill(RIGHT, y, item.role, TEAL, MINT, right=True, size=26, weight='bold')
        if item.number:
            c.text(RIGHT - side - 16, y, f'第{pos}首', 26, MUTED, anchor='r', line=48)
            side += 16 + c.measure(f'第{pos}首', 26)
        left, room = X, ROOM
        first = _chart(c, left, y, item.chart, room - side - 24, 33, 50)
        y += max(52, first) + 4
        y += _para(c, left, y, item.goal, 28, BODY, width=room) + 12
        if not item.feedback:
            y += 14
            parts.card(c, mark, top, y)
            y += 20
            continue
        inner, start = len(c.ops), y
        shift = 34 if icon else 0
        if icon == 'check':
            c.check(left + 34, y + 30, 26, color)
        elif icon == 'sparkle':
            c.sparkle(left + 34, y + 30, 26)
        y += 8 + _para(c, left + 20 + shift, y + 8, item.feedback, 28, color, 'bold', room - 40 - shift, 44) + 8
        c.ops.insert(inner, ('rect', left, start, RIGHT, y, 16, fill, None, 0))
        y += 26
        parts.card(c, mark, top, y)
        y += 20
    if not confirm:
        for text in (data.help[:1] if c.clickable else data.help):
            y += _para(c, MARGIN, y + 6, text, 27, MUTED)
        y += 6
    return y + MARGIN


LAYOUTS = {'letter': letter, 'month_review': month, 'checklist': checklist, 'checklist_clear': checklist,
           'self_practice': checklist}
