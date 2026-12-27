"""R2.1 ten bond stages, stories, preferred name and level gifts.

settle grants what a level or stage gives, once; attach only reads. Home and
voice use profile['bond_name'], profile['nickname'] and address().
"""
from datetime import datetime
import json
import re
import unicodedata

from . import bond_catalog, story_book, visits, voice
from .bond_catalog import requirement
from .features import Hint
from .presentation import relationship as display
from .presentation.copy import TRACKS
from .presentation.relationship import LAYOUTS, render  # noqa: F401 - feature hooks
from .presentation.safety import safe_name
from .qq import Command
from .reward_weeks import SHANGHAI, WEEK
from .views import level_progress
from .weekly_budget import bond_week, ways

PAGES = {'羁绊': 'bond', '故事': 'stories', '称呼': 'nickname', '成长礼物': 'gifts'}
DEFAULT_NAME = '默认'
NAME_LIMIT = 12
ADJUSTED = 'bond.adjusted'
# Combining marks, emoji, dots, slashes, brackets and @ are all outside this set.
_LETTER = r'0-9A-Za-z\u3005\u3041-\u3096\u30a1-\u30fa\u30fc\u4e00-\u9fff'
_NAME = re.compile(f'[{_LETTER}][{_LETTER} ·・_-]*')


def parse(tail):
    if tail in ('羁绊', '故事', '称呼', '成长礼物'):
        return Command(tail)
    story = re.fullmatch(r'故事\s+(?:第)?#?([1-9][0-9]{0,3})(?:篇)?', tail)
    if story:
        return Command('故事', number=int(story[1]))
    name = re.fullmatch(r'称呼\s+(.+)', tail)
    if name:
        return Command('称呼', 'r2.nickname', preference=name[1])
    return None


def subject(command, state):
    page = state['feature'].get('page')
    return page.id if page else ''


# --- preferred name ---------------------------------------------------------

def check_name(value):
    """(clean name, '') or ('', reason code). Only letters, digits, kana and Han reach a chat or a picture."""
    clean = ' '.join(unicodedata.normalize('NFKC', value).split())
    if len(clean) > NAME_LIMIT:
        return '', 'name_length'
    if clean == DEFAULT_NAME or not _NAME.fullmatch(clean) or safe_name(clean) != clean:
        return '', 'name_invalid'
    return clean, ''


def address(profile, text, *, default=''):
    """'小夏，' + text, or just the text when no name was chosen."""
    name = profile.get('nickname') or default
    return f'{name}，{text}' if name else text


def act(conn, grant, command, now, *, receipt=None):
    player = grant.player_id
    if command.preference == DEFAULT_NAME:
        conn.execute("DELETE FROM makina_setting WHERE player=? AND name='nickname'", (player,))
        return 'name_reset'
    profile = conn.execute('SELECT p.exp,p.sand,p.bond,(SELECT c.rules FROM cycle c WHERE c.player=p.player '
                           'ORDER BY c.week DESC LIMIT 1) AS frozen FROM profile p WHERE p.player=?', (player,)).fetchone()
    rules = json.loads(profile['frozen'])
    if level_progress(profile, bond_catalog.current(profile['frozen'], rules))['bond_level'] < bond_catalog.NICKNAME_LEVEL:
        return 'name_locked'
    name, problem = check_name(command.preference)
    if problem:
        return problem
    conn.execute("INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,'nickname',?,?) "
                 'ON CONFLICT(player,name) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
                 (player, name, now))
    return 'name_saved'


# --- settlement -------------------------------------------------------------

def _note_adjustment(conn, player, now):
    """Once per player: did the lower thresholds alone raise the stage? The points themselves never change."""
    if conn.execute('SELECT 1 FROM makina_setting WHERE player=? AND name=?', (player, ADJUSTED)).fetchone():
        return
    raw = conn.execute(bond_catalog.LATEST_RULES, (player,)).fetchone()[0]
    rules = json.loads(raw)
    if not rules.get('weekly_bond'):
        return
    # Points paid by this very settlement are practice. A stage they reach under the old thresholds too is real progress.
    total, earlier = conn.execute('SELECT COALESCE(SUM(bond),0),COALESCE(SUM(CASE WHEN at<? THEN bond ELSE 0 END),0) '
                                  'FROM reward WHERE player=?', (now, player)).fetchone()
    old = level_progress(dict(exp=0, bond=total), rules)['bond_level']
    new = level_progress(dict(exp=0, bond=earlier), bond_catalog.current(raw, rules))['bond_level']
    conn.execute('INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,?,?,?) ON CONFLICT(player,name) DO NOTHING',
                 (player, ADJUSTED, str(new if new > old else 0), now))


def settle(conn, grant, now, state):
    player, counts = grant.player_id, state['achievement_counts']
    _note_adjustment(conn, player, now)
    levels = dict(level=counts['makina_level'], bond_level=counts['bond_level'])
    due = [gift for gift in bond_catalog.GIFTS if bond_catalog.reached(gift.track, gift.level, levels)]
    if not due:
        return
    held = {row[0] for row in conn.execute('SELECT item_id FROM inventory_entitlement WHERE player=?', (player,))}
    for gift in due:
        if gift.item not in held:
            inserted = conn.execute('INSERT INTO inventory_entitlement VALUES(?,?,?,?) ON CONFLICT(player,item_id) DO NOTHING',
                                    (player, gift.item, now, gift.source))
            if inserted.rowcount:
                state.setdefault('new_gifts', []).append(gift.name)


# --- reading ----------------------------------------------------------------

def _stories(profile):
    return [page for page in bond_catalog.PAGES if page.id in story_book.STORIES
            and bond_catalog.reached(page.track, page.level, profile)]


def _gifts(inventory):
    return [gift for gift in bond_catalog.GIFTS if gift.item in inventory]


def hints(conn, grant, state, now):
    profile = state['profile']
    stories, gifts = _stories(profile), _gifts(state['inventory'])
    named = profile['bond_level'] < bond_catalog.NICKNAME_LEVEL or profile['nickname']
    keys = [*(f'story/{page.id}' for page in stories), *(f'gift/{gift.source}' for gift in gifts)]
    if profile['bond_adjusted']:
        keys.append(ADJUSTED)
    if not named:
        keys.append('nickname/offer')
    seen = visits.seen(conn, grant.player_id, keys)
    if profile['bond_adjusted'] and ADJUSTED not in seen:
        yield Hint(72, f"羁绊阶段的门槛调低了，现在是「{profile['bond_name']}」", '看看羁绊', 'makina 羁绊')
    fresh = [gift for gift in gifts if f'gift/{gift.source}' not in seen]
    if fresh:
        text = f'收到成长礼物「{fresh[0].name}」' if len(fresh) == 1 else f'新收到 {len(fresh)} 件装扮'
        yield Hint(68, text, '看看礼物', 'makina 成长礼物')
    unread = [page for page in stories if f'story/{page.id}' not in seen]
    if len(unread) == 1:
        title = story_book.STORIES[unread[0].id].title
        yield Hint(66 if unread[0].number > 1 else 35, f'可以翻开故事「{title}」了', '翻开故事', f'makina 故事 {unread[0].number}')
    elif unread:
        yield Hint(66, f'有 {len(unread)} 篇故事可以翻开', '看看故事', 'makina 故事')
    if not named and 'nickname/offer' not in seen:
        yield Hint(45, '现在可以告诉我怎么称呼你了', '设置称呼', 'makina 称呼')


def _bond_facts(conn, player, state, now):
    week = state['cycle']['start']
    rows = {row['week']: row for row in conn.execute(
        'SELECT week,rules,grace_end FROM cycle WHERE player=? AND week IN (?,?)', (player, week, week - WEEK))}
    rules = json.loads(rows[week]['rules'])
    facts = bond_week(conn, player, week, rules)
    pending = None
    last = rows.get(week - WEEK)
    if last and now < last['grace_end']:
        old_rules = json.loads(last['rules'])
        value = bond_week(conn, player, week - WEEK, old_rules, settle=True).value(old_rules)
        if value:
            pending = (value, last['grace_end'])
    return dict(facts=facts, rules=rules, value=facts.value(rules), settles=rows[week]['grace_end'], pending=pending,
                ways=ways(facts, rules, state['opportunities_used'] < state['opportunities_limit']))


def attach(conn, grant, state, command, now):
    player, profile = grant.player_id, state['profile']
    stories = _stories(profile)
    data, events = {}, []
    if command.page_name == '羁绊':
        data = _bond_facts(conn, player, state, now)
        events = [f"bond/{profile['bond_level']}"]
        if profile['bond_adjusted']:
            events.append(ADJUSTED)
    elif command.page_name == '故事':
        page = next((p for p in bond_catalog.PAGES if p.number == command.number), None)
        if command.number is None:
            read = visits.seen(conn, player, [f'read/{p.id}' for p in stories])
            data = dict(read={p.id for p in stories if f'read/{p.id}' in read})
            events = [f'story/{p.id}' for p in stories]
        elif page in stories:
            data = dict(page=page)
            events = [f'story/{page.id}', f'read/{page.id}']
        else:
            data = dict(locked=page if page and page.id in story_book.STORIES else None)
    elif command.page_name == '成长礼物':
        events = [f'gift/{gift.source}' for gift in _gifts(state['inventory'])]
    elif command.page_name == '称呼':
        events = ['nickname/offer'] if profile['bond_level'] >= bond_catalog.NICKNAME_LEVEL else []
    # The receipt is written after delivery, so an undelivered page leaves its hint in place.
    # Only what this reply says for the first time needs a claim before sending.
    told = visits.seen(conn, player, events)
    state['visit_trace'] = dict(events=tuple(key for key in events if key not in told), basis={})
    if command.page_name == '称呼':
        outcome = state.get('collection_outcome')
        if outcome == 'name_saved' and profile['nickname']:
            data['line'] = voice.page_line(conn, player, state, now, 'nickname', name=profile['nickname'])
        elif outcome == 'name_reset' and not profile['nickname']:
            data['line'] = voice.page_line(conn, player, state, now, 'nickname_off')
    return dict(data, name=command.page_name, number=command.number)


# --- display ----------------------------------------------------------------

def _day(stamp):
    day = datetime.fromtimestamp(stamp, SHANGHAI)
    return f'{day.month} 月 {day.day} 日'


def _changes(level):
    """Only what this stage really unlocks."""
    found = [f'故事「{story_book.STORIES[p.id].title}」' for p in bond_catalog.PAGES
             if p.track == 'bond' and p.level == level and p.id in story_book.STORIES]
    found += [f'{g.kind}「{g.name}」' for g in bond_catalog.GIFTS if g.track == 'bond' and g.level == level]
    if level == bond_catalog.NICKNAME_LEVEL:
        found.append('可以设置我对你的称呼')
    return tuple(found)


def _next_step(data):
    charts, directions, fresh = data['ways']
    routes = []
    if charts is not None:
        routes.append(f'再练 {charts} 张不同谱面')
    if directions is not None:
        routes.append(f'再添 {directions} 种练习方向')
    if fresh is not None:
        routes.append(f'用本周没练过的谱面再添 {fresh} 种方向' if data['facts'].credited else f'这周练到 {fresh} 种方向')
    if not routes:
        return ''
    return '，或'.join(routes) + '，就能多得 1 点。'


def _week(data, *, maxed):
    facts, rules, value = data['facts'], data['rules'], data['value']
    rule = rules.get('weekly_bond')
    names = tuple(label for key, label in TRACKS.items()
                  if key in (facts.directions if rule else facts.directions | facts.credited))
    if rule:
        cap, ticks = rule['cap'], [display.Tick('本周第一次练习' if n == 1 else f'练过 {n} 张不同谱面',
                                                f'{min(facts.charts, n)}/{n}', facts.charts >= n) for n in rule['charts']]
        many = len(facts.directions) >= rule['directions']
        ticks.append(display.Tick(f"练过 {rule['directions']} 种方向，或完成长期挑战",
                                  '长期挑战' if facts.long and not many else
                                  f"{min(len(facts.directions), rule['directions'])}/{rule['directions']}", many or facts.long))
        higher = facts.by_kinds(rules) > facts.by_charts(rule)
        note = (f'这周的方向更丰富，按 {len(facts.credited)} 种方向记 {value} 点，取较高的一种。' if higher else '')
        help_text = '自己选的谱面也算练习。长期挑战指收到推荐目标至少 30 天后首次达成。'
    else:
        values = rules['bond_by_behavior_count']
        cap = values[-1]
        ticks = [display.Tick(f'练过 {n} 种方向', f'{min(len(facts.credited), n)}/{n}', len(facts.credited) >= n)
                 for n, points in enumerate(values) if points]
        note, help_text = '', '方向按本周计入奖励的练习来数。'
    advice = '' if maxed else _next_step(data) if value < cap else f'本周 {cap} 点已经满了。'
    return display.WeekBond(value, cap, tuple(ticks), names, note, advice,
                            help_text, _day(data['settles']),
                            f"上周的 {data['pending'][0]} 点，{_day(data['pending'][1])}起更新时记入。" if data['pending'] else '')


def _project_bond(data, profile):
    level = profile['bond_level']
    stage, following = bond_catalog.STAGE[level], bond_catalog.STAGE.get(level + 1)
    thresholds = ((data['rules'].get('weekly_bond') or {}).get('thresholds') or data['rules']['bond_thresholds'])
    line = address(profile, stage.line)
    if level == bond_catalog.NICKNAME_LEVEL and profile['nickname']:
        line = f"{profile['nickname']}，下一首想自己挑，还是一起看看？"
    page = next((p.number for p in bond_catalog.PAGES if p.track == 'bond' and p.level == level
                 and p.id in story_book.STORIES), None)
    return display.BondPage(
        level, stage.name, line, profile['bond'], profile['bond_progress'], profile['bond_needed'],
        following.name if following else '', _changes(level + 1) if following else (),
        tuple(display.Step(s.level, s.name, points, s.level <= level) for s, points in zip(bond_catalog.STAGES, thresholds)),
        _week(data, maxed=following is None), page, level >= bond_catalog.NICKNAME_LEVEL,
        '羁绊阶段的门槛调低了。已有点数没有变，更早到了这个阶段。' if profile['bond_adjusted'] == level else '')


def _project_stories(data, profile):
    if data['number'] is None:
        rows = tuple(display.StoryRow(p.number, story_book.STORIES[p.id].title, requirement(p.track, p.level), p.track,
                                      bond_catalog.reached(p.track, p.level, profile), p.id in data['read'])
                     for p in bond_catalog.PAGES if p.id in story_book.STORIES)
        return display.StoryList(rows)
    page = data.get('page')
    if page is None:
        locked = data['locked']
        now = profile['bond_level' if locked and locked.track == 'bond' else 'level']
        return display.StoryPage(data['number'], '', (), requirement(locked.track, locked.level) if locked else '',
                                 f'现在是 {now} 级' if locked else '')
    story = story_book.STORIES[page.id]
    opened = [p.number for p in _stories(profile)]
    at = opened.index(page.number)
    return display.StoryPage(page.number, story.title, story.paragraphs, requirement(page.track, page.level), '',
                             opened[at - 1] if at else None, opened[at + 1] if at + 1 < len(opened) else None)


def _project_gifts(profile, inventory):
    rows = [display.GiftRow(g.track, g.level, g.kind, g.name, requirement(g.track, g.level),
                            datetime.fromtimestamp(inventory[g.item], SHANGHAI).strftime('%Y.%m.%d')
                            if g.item in inventory else '') for g in bond_catalog.GIFTS]
    rows += [display.GiftRow('level', p.level, '故事', story_book.STORIES[p.id].title, requirement('level', p.level),
                             '可以翻开' if profile['level'] >= p.level else '', p.number)
             for p in bond_catalog.PAGES if p.track == 'level' and p.id in story_book.STORIES]
    return display.GiftPage(tuple(sorted(rows, key=lambda row: (row.track == 'bond', row.level, row.story is not None))),
                            profile['level'], profile['bond_level'])


def project(data, state, catalog):
    profile, name = state['profile'], data['name']
    if name == '羁绊':
        return _project_bond(data, profile)
    if name == '故事':
        return _project_stories(data, profile)
    if name == '成长礼物':
        return _project_gifts(profile, state['inventory'])
    outcome = state.get('collection_outcome')
    return display.NamePage(profile['nickname'], profile['bond_level'] >= bond_catalog.NICKNAME_LEVEL,
                            outcome if outcome in display.NAME_RESULTS else '',
                            profile['bond_level'], NAME_LIMIT, data.get('line', ''))
