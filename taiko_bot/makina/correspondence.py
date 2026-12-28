"""R2.3 weekly letters, monthly reviews and the next-session list.

A review is written when its owner opens the page after the period ends, one row per account
and period, and never pushed anywhere. What was written stays: the row keeps its own words and
the ids of the ledger facts behind them. Facts that arrive later are appended as a dated note.
"""
from collections import Counter
from datetime import datetime
import json
import re

from taiko_bot.portfolio.acceptance import digest
from . import (chapter_evidence, checklist, goal_rewards, goal_suggestions, keepsakes,
               practice_choices, practice_revision, story_book, visits, voice)
from .companion import RETURN_AFTER
from .features import Hint
from .ledger import encode
from .presentation import correspondence as view
from .presentation.safety import safe_name
from .qq import Command
from .release_calendar import ANCHOR
from .reward_weeks import SHANGHAI, WEEK, week_start
from .shared_experience_evidence import crown_change

PAGES = {'回信': 'letter', '月报': 'month_review', '清单': 'checklist', '清空清单': 'checklist_clear',
         '自主练习': 'self_practice'}
KINDS = {'回信': 'week', '月报': 'month'}
LAYOUTS = view.LAYOUTS
render = view.render
DAY = 86_400
CATCH_UP = 4   # letters written in one visit, newest weeks with practice first
ENOUGH = 5     # charts a month needs, on both sides, before two months are compared
WAYS = ('score_growth', 'specialist', 'crown', 'discovery')

# Her own words when the voice book has none that fits, mostly older letters. Nothing here claims a fact.
SPARE = {
    'week_letter_open': ('把这一周翻过来看了一遍，挑几件写给你。', '先把这一周折好，放进信封里。',
                         '咚、咔。这一周的鼓点，我写在这封信里了。'),
    'week_letter_close': ('下次想敲哪一首，还是听你的。', '信就写到这里。想练的时候，我陪你挑歌。',
                          '先歇一歇也好，这封信会一直留着。'),
    'month_open': ('一个月的练习，摊开来看是这样的。', '把这一页合上之前，先和你一起翻一遍。'),
    'month_close': ('新的一个月，也挑自己喜欢的歌就好。', '这一页写完啦，下个月再接着记。'),
}
SCENES = {'week': ('week_letter_open', 'week_letter_close'), 'month': ('month_open', 'month_close')}


# Grammar

def parse(tail):
    match = re.fullmatch(r'自主练习(?:\s+第?([1-9][0-9]{0,3})页?)?', tail)
    if match:
        return Command('自主练习', page=int(match[1] or 1))
    match = re.fullmatch(r'(回信|月报)(?:\s+(?:第)?([1-9][0-9]{0,3})(?:封)?)?', tail)
    if match:
        return Command(match[1], 'r2.review', int(match[2]) if match[2] else None)
    if tail == '新回信':
        return Command('回信', 'r2.review', preference=tail)
    if tail in ('清单', '练习清单', '加入清单'):
        return Command('清单')
    if tail == '清空清单':
        return Command('清空清单')
    plain = {'确认清空清单': 'r2.list_clear', '延续清单': 'r2.list_keep'}.get(tail)
    if plain:
        return Command('清单', plain)
    match = re.fullmatch(r'加入清单\s+(热身|延续|挑战|推荐)', tail)
    if match:
        return Command('清单', 'r2.list_add', preference=match[1])
    match = re.fullmatch(r'加入清单\s+(目标|回忆|自主)\s+#?([1-9][0-9]{0,18})', tail)
    if match and int(match[2]) < 2 ** 63:
        return Command('清单', 'r2.list_add', int(match[2]), preference=match[1])
    match = re.fullmatch(r'(移出清单|清单上移)\s+#?([1-9][0-9]?)', tail)
    if match:
        return Command('清单', 'r2.list_remove' if match[1] == '移出清单' else 'r2.list_top', int(match[2]))
    return None


# Periods and their facts

def _month(stamp):
    """[start, end) of the Shanghai month."""
    day = datetime.fromtimestamp(stamp, SHANGHAI)
    first = datetime(day.year, day.month, 1, tzinfo=SHANGHAI)
    following = datetime(day.year + day.month // 12, day.month % 12 + 1, 1, tzinfo=SHANGHAI)
    return int(first.timestamp()), int(following.timestamp())


def _span(kind, stamp):
    if kind == 'month':
        return _month(stamp)
    start = week_start(stamp)
    return start, start + WEEK


def _inside(at, lower, upper, start, end):
    """True, False, or None when the evidence only touches the period."""
    if at is not None:
        return start <= at < end
    if upper is None or upper < start:
        return False
    if lower is None:
        return None if upper < end else False
    if lower >= end:
        return False
    return True if start <= lower and upper < end else None


def _ledger(conn, player, start, end, columns):
    # Two index ranges: facts with a reward week, and the few no week could claim.
    query = f'SELECT {columns} FROM practice_event e WHERE e.player=? AND {practice_revision.current()} AND '
    return conn.execute(
        query + 'reward_week>=? AND reward_week<? UNION ALL ' + query +
        'reward_week IS NULL AND interval_end>=? AND (interval_start IS NULL OR interval_start<?)',
        (player, week_start(start), end, player, start, end)).fetchall()


def _basis(conn, player, start, end):
    ids = sorted(row[0] for row in _ledger(conn, player, start, end, 'id'))
    return ids, digest(ids)


def _collect(conn, player, start, end):
    """Facts of the period and the charts whose only evidence crosses its edge."""
    inside, unsure, seen = [], set(), set()
    # A play can be dated by its own clock. A goal reached somewhere within
    # several plays only has their interval, exactly as in shared_experience.
    rows = _ledger(conn, player, start, end,
                   'id,kind,chart,target_id,publication,occurred_at,interval_start,interval_end,spec,detail')
    for row in sorted(rows, key=lambda row: row['id']):
        spec, detail = json.loads(row['spec']), json.loads(row['detail'])
        goal = row['kind'] in ('goal', 'gold')
        if goal and not goal_rewards.counts(spec):
            continue
        # Evidence repairs may prove one play again in a later publication.
        stage_cnt = detail['current_observation']['record'].get('stage_cnt')
        endpoint = (row['kind'], row['chart'], row['target_id'], stage_cnt)
        if endpoint in seen:
            continue
        at = row['occurred_at'] if row['kind'] == 'play' or detail.get('delta') == 1 else None
        place = _inside(at, row['interval_start'], row['interval_end'], start, end)
        if place or chapter_evidence.session_pass(row, spec, start, end):
            seen.add(endpoint)
            gold = place and goal and (row['kind'] == 'gold'
                                      or goal_rewards.confirmed(spec, detail, period=(start, end)))
            inside.append(dict(id=row['id'], kind=row['kind'], chart=row['chart'], target=row['target_id'], at=at,
                               stage_cnt=stage_cnt,
                               lower=row['interval_start'], upper=row['interval_end'], gold=bool(gold),
                               publication=row['publication'], crown=crown_change(row['kind'], spec, detail),
                               independent=row['kind'] == 'play' and spec.get('origin') == 'self',
                               way=spec.get('behavior_category', spec['category'])))
        elif place is None:
            unsure.add(row['chart'])
    return inside, unsure - {row['chart'] for row in inside}


def _counts(rows, unsure):
    return dict(charts=len({row['chart'] for row in rows}),
                goals=len({row['target'] for row in rows if row['kind'] == 'goal'}),
                golds=len({row['target'] for row in rows if row['gold']}), unsure=len(unsure))


def _verified(conn, grant, now, rows, catalog, start, end, cards=()):
    """Inspect at most eight pages of 48 groups, including only evidence of this period."""
    # A favourite from the first day of a busy month may be older than the latest eight pages.
    selected = {(card.chart, card.sort_at) for card in cards if card.chart in catalog}
    groups = {(row['chart'], row['publication']): None for row in rows
              if (row['chart'], row['at'] or row['upper']) in selected}
    for row in reversed(rows):
        if len(groups) >= 8 * 48:
            break
        if row['chart'] in catalog:
            groups[row['chart'], row['publication']] = None
    groups = list(groups)[:8 * 48]
    ids = {row['id'] for row in rows}
    # Preserve the original page boundaries. A kept card can itself quote
    # a plain practice key, so it always gets the complete verification.
    stages = None
    if not cards and rows and 'stage_cnt' in rows[0].keys():
        stages = {row['id']: row['stage_cnt'] for row in rows}
    for offset in range(0, len(groups), 48):
        page = chapter_evidence.period_experiences(conn, grant, now, groups[offset:offset + 48], start, end,
                                                  highlight_stages=stages)
        for item in page:
            if ids.intersection(item.event_ids):
                yield item


def _moments(items):
    """The verified breakthroughs behind these facts, best first."""
    found = [item for item in items if item.kind != 'practice']
    found.sort(key=lambda item: (-item.priority, -(item.pb_delta or 0), -item.cursor))
    return [dict(chart=item.chart, kind=item.kind, crown=item.crown, goal=item.goal, gold=item.gold, level=item.level,
                 first=item.first_play, pb=[item.pb_before, item.pb_after] if item.pb_delta else None,
                 days=item.long_days, at=item.occurred_at, lower=item.interval_start, upper=item.interval_end,
                 keys=list(item.keys)) for item in found]


def _changes(moments):
    changes = {}
    for item in moments:
        if item['pb']:
            low, high = changes.get(item['chart'], item['pb'])
            changes[item['chart']] = [min(low, item['pb'][0]), max(high, item['pb'][1])]
    return sorted(([chart, *pair] for chart, pair in changes.items()), key=lambda row: row[1] - row[2])[:3]


def _month_extra(rows, moments, start, end):
    plays = [row for row in rows if row['kind'] == 'play']
    weekly = {week: set() for week in range(week_start(start), end, WEEK)}
    for row in plays:
        first, last = (row['at'], row['at']) if row['at'] is not None else (row['lower'], row['upper'])
        if week_start(first) == week_start(last):
            weekly[week_start(first)].add(row['chart'])
    frequent = Counter(row['chart'] for row in plays)
    ways = {way: len({row['chart'] for row in rows if row['way'] == way}) for way in WAYS}
    crowns = {}
    # The display shortlist is bounded, the month's earned crowns are not.
    for row in rows:
        if row['crown']:
            crowns.setdefault(row['crown'], set()).add(row['chart'])
    return dict(bars=[[max(week, start), len(charts)] for week, charts in weekly.items()],
                frequent=[[chart, count] for chart, count in frequent.most_common(3) if count > 1],
                ways={way: count for way, count in ways.items() if count},
                changes=_changes(moments),
                crowns={kind: len(charts) for kind, charts in crowns.items()})


def _distinct(moments, limit):
    return list({item['chart']: item for item in reversed(moments)}.values())[::-1][:limit]


# Writing

def _bond(conn, player):
    row = conn.execute("SELECT bond_level FROM makina_visit WHERE player=? AND kind='visit' "
                       'ORDER BY delivered_at DESC,id DESC LIMIT 1', (player,)).fetchone()
    return (row and row[0]) or 1


def _say(scene, facts, bond, now, shown, turn, allowed):
    """(copy id, words). A line that would be untrue here is passed over; without any, her neutral words serve."""
    for _ in voice.options(scene, facts, bond):
        line = voice.choose(scene, facts, bond, now, shown)
        if allowed(line):
            return line.id, line.render(facts)
        shown = ((line.id, now), *shown)
    return '', SPARE[scene][turn % len(SPARE[scene])]


def _facts(kind, counts, found, body, catalog):
    """Only what the ledger proves, in the names voice.py lists. A missing fact is left out."""
    charts = counts['charts']
    if not charts:
        return {} if counts['unsure'] else dict(quiet=True)
    facts = dict(charts=charts) if charts > 1 else {}
    if kind == 'month':
        frequent = body['frequent']
        if frequent and (len(frequent) == 1 or frequent[0][1] > frequent[1][1]) and frequent[0][0] in catalog:
            facts['title'] = catalog[frequent[0][0]].name
        return dict(facts, crowns=sum(body['crowns'].values()),
                    sparse=charts < ENOUGH or sum(bool(count) for _, count in body['bars']) < 2)
    if found and found[0]['chart'] in catalog:
        facts['title'] = catalog[found[0]['chart']].name
    return dict(facts, single=charts == 1 and not counts['unsure'], golds=counts['golds'], goals=counts['goals'],
                combo=[item['crown'] for item in found].count('full_combo') == 1)


def _words(conn, player, kind, facts, now, turn, *, latest, advice=(), catalog):
    """Opening and closing, chosen once and kept in the row so a letter never changes its tone."""
    shown = []
    for row in conn.execute('SELECT payload,created_at FROM makina_review WHERE player=? AND kind=? '
                            'ORDER BY start_at DESC LIMIT 8', (player, kind)):
        shown.extend((copy_id, row['created_at']) for copy_id in json.loads(row['payload'])['copies'])

    def allowed(line):
        # 「上周」 is only the week right before the writing. 「建议只有一条」 needs exactly one,
        # and 「趋势」 a month large enough to show one.
        return ((kind == 'month' or latest or not any(word in line.text for word in ('上周', '新的一周')))
                and (not line.id.endswith('.one_advice') or len(advice) == 1)
                and (not line.id.endswith('month_close.reference') or not facts.get('sparse')))
    opening, closing = SCENES[kind]
    bond, shown = _bond(conn, player), tuple(shown)
    said = [_say(opening, facts, bond, now, shown, turn, allowed)]
    if facts and not facts.get('quiet'):
        following = {}
        if advice:
            following['next_title'] = catalog[advice[0]['chart']].name
            if advice[0]['gap']:
                following['gap'] = f"{advice[0]['gap']:,}"
        said.append(_say(closing, following, bond, now, shown, turn, allowed))
    return dict(opening=said[0][1], closing=said[1][1] if len(said) > 1 else '',
                copies=[copy_id for copy_id, _ in said if copy_id])


def _away(conn, player, now):
    """She may say 「你不在的这段日子」 only after a real gap between openings, without practice in between."""
    query = 'SELECT {}(delivered_at) FROM makina_visit WHERE player=? AND delivered_at'
    before = conn.execute(query.format('MAX') + '<?', (player, now - DAY)).fetchone()[0]
    back = conn.execute(query.format('MIN') + '>=?', (player, now - DAY)).fetchone()[0] or now
    return bool(before) and back - before >= RETURN_AFTER and conn.execute(
        "SELECT 1 FROM practice_event e WHERE player=? AND reward_week>=? AND kind='play' AND " +
        practice_revision.current() + " LIMIT 1",
        (player, week_start(before) + WEEK)).fetchone() is None


# Fixed memories with a page of their own. Each page is enclosed once, in the first ordinary letter after it.
KEEPSAKE_PAGES = {'gold': 'letter/first_gold', 'fc': 'letter/full_combo', 'long': 'letter/long_goal',
                  'met100': 'letter/hundred_days'}


def _keepsake_page(conn, player, end):
    dated = []
    for row in conn.execute('SELECT kind,occurred_at,item_id FROM growth_memory WHERE player=? AND kind IN ('
                            + ','.join('?' * len(KEEPSAKE_PAGES)) + ')', (player, *KEEPSAKE_PAGES)):
        day = row['item_id'][4:] if row['item_id'].startswith('day/') else None
        at = row['occurred_at'] or (int(day) if day else None)
        # Without a date it could belong to any week, and an old one is no longer news.
        if at is not None and end - 8 * WEEK <= at < end:
            dated.append((at, KEEPSAKE_PAGES[row['kind']]))
    for _, story in sorted(dated):
        if not conn.execute("SELECT 1 FROM makina_review WHERE player=? AND kind='week' AND payload LIKE ? LIMIT 1",
                            (player, f'%"{story}"%')).fetchone():
            return story
    return ''


def _enclosure(conn, player, counts, start, end, now, *, first, latest):
    """At most one of her own pages, and only where its title is true. '' for an ordinary week."""
    if first:
        return 'letter/first_week'
    new_year = datetime(datetime.fromtimestamp(end - 1, SHANGHAI).year, 1, 1, tzinfo=SHANGHAI).timestamp()
    if latest and start <= new_year < end:
        return 'letter/new_year'
    if counts['charts'] or counts['unsure']:
        return _keepsake_page(conn, player, end)
    recent = {json.loads(row[0]).get('story') for row in conn.execute(
        "SELECT payload FROM makina_review WHERE player=? AND kind='week' ORDER BY start_at DESC LIMIT 8", (player,))}
    if latest and 'letter/return' not in recent and _away(conn, player, now):
        return 'letter/return'
    return '' if 'letter/quiet_week' in recent else 'letter/quiet_week'


def _advice(conn, grant, now, catalog, rows):
    """At most two next songs. A gap is read now, at writing time, and is shown as such."""
    found = checklist.ideas(conn, grant, now, catalog)
    order = sorted(found.items(), key=lambda pair: (not pair[1].near, ('continue', 'warmup', 'challenge').index(pair[0])))
    suggested = [dict(target=item.number, chart=item.chart, role=role, gap=item.gap if item.near else None,
                      line='金合格线' if item.passed else '普通目标') for role, item in order[:2]]
    # An original recommendation and a song the player chose can share the page, never the same slot.
    own = {row['chart']: row['id'] for row in rows if row['independent'] and row['chart'] in catalog}
    if suggested:
        own.pop(suggested[0]['chart'], None)
    verified = practice_choices.verified(conn, grant, now, sorted(own.values(), reverse=True)[:24])
    selected = [dict(target=None, play=number, chart=verified[number], role='free', gap=None, line='')
                for number in sorted(verified, reverse=True)[:2]]
    return (suggested[:1] + selected + suggested[1:])[:2]


def _kept(cards, moments, catalog, verified):
    """A card can combine an in-month FC with a PB or gold whose dates straddle the boundary."""
    kept = []
    allowed = {key for item in verified for key in item.keys}
    for memory in cards:
        keys = memory.detail.get('keys')
        if keepsakes.later_gold(memory.detail) or not keys or not allowed.issuperset(keys):
            continue
        if memory.chart in catalog:
            card = keepsakes.card(memory, catalog)
            lines = (*card.change.splitlines(), *card.result.splitlines())
            # A memory titled “新最佳，899,100 分” already names that score. Keep the gain.
            text = '，'.join(line for line in lines if line and not (
                line.startswith(('个人最佳 ', '最佳成绩多了 ')) and line.partition(' ')[2] in card.title and len(lines) > 1))
            kept.append(dict(chart=memory.chart, number=memory.number, title=card.title, text=text,
                             at=memory.occurred_at, lower=memory.interval_start, upper=memory.interval_end))
    held = {item['chart'] for item in kept}
    return (kept + [item for item in moments if item['chart'] not in held])[:3]


def _body(conn, grant, kind, rows, unsure, start, end, now, catalog):
    """(stored facts, every breakthrough found)."""
    ids = [row['id'] for row in rows]
    cards = keepsakes.representative(conn, grant.player_id, start, end) if kind == 'month' else ()
    verified = tuple(_verified(conn, grant, now, rows, catalog, start, end, cards))
    moments = _moments(verified)
    body = dict(ids=ids, counts=_counts(rows, unsure), played=[], moments=_distinct(moments, 3 if kind == 'month' else 1),
                independent=len({row['chart'] for row in rows if row['independent']}))
    if cards:
        body['moments'] = _kept(cards, body['moments'], catalog, verified)
    body['played'] = list(dict.fromkeys(row['chart'] for row in rows if row['chart'] in catalog))[:3]
    if kind == 'month':
        body.update(_month_extra(rows, moments, start, end))
    return body, moments


def _write(conn, grant, kind, start, end, now, catalog, readings, *, latest):
    player = grant.player_id
    turn = conn.execute('SELECT COUNT(*) FROM makina_review WHERE player=? AND kind=?', (player, kind)).fetchone()[0]
    rows, unsure = readings
    payload, found = _body(conn, grant, kind, rows, unsure, start, end, now, catalog)
    counts, week = payload['counts'], kind == 'week'
    advice = _advice(conn, grant, now, catalog, rows) if latest and rows and week else []
    payload.update(_words(conn, player, kind, _facts(kind, counts, found, payload, catalog), now, turn,
                          latest=latest, advice=advice, catalog=catalog), notes=[], next=advice,
                   story=_enclosure(conn, player, counts, start, end, now, first=not turn, latest=latest) if week else '')
    payload['total'] = payload['counts']
    conn.execute('INSERT INTO makina_review(player,kind,start_at,end_at,basis,payload,created_at,updated_at) '
                 'VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(player,kind,start_at) DO NOTHING',
                 (player, kind, start, end, _basis(conn, player, start, end)[1], encode(payload), now, now))


def _amend_month(old, body, catalog):
    """The month's opening and table quote the same revised totals."""
    kept = {item['chart'] for item in old['moments']}
    moments = (old['moments'] + [item for item in body['moments'] if item['chart'] not in kept])[:3]
    # Nothing from the previous report was withdrawn. A new reader may
    # have evidence for a different chart, but neither endpoint of a
    # comparison can be borrowed from a different binding.
    changes = {row[0]: row for row in old['changes']}
    changes.update((row[0], row) for row in body['changes'])
    payload = dict(old, **{key: body[key] for key in ('ids', 'bars', 'frequent', 'ways', 'crowns', 'independent')},
                   moments=moments, changes=sorted(changes.values(), key=lambda row: row[1] - row[2])[:3])
    line = voice.INDEX.get(old['copies'][0]) if old['copies'] else None
    if line and line.scene == 'month_open' and line.required:
        said = line.render(_facts('month', body['counts'], (), body, catalog))
        payload['opening'] = said or SPARE['month_open'][0]
        if not said:
            payload['copies'] = old['copies'][1:]
    return payload


def _empty_highlight(conn, grant, kind, start, end, now, catalog, old):
    """The first reader of a shared archive may lack this particular play's binding."""
    if old['moments'] or old['notes'] or not old['ids']:
        return old
    # Try a small tail of the original ids. Never use another binding's
    # observation or create a new suggestion on the already signed page.
    ids = old['ids'][-24:]
    rows = conn.execute(
        "SELECT id,chart,publication,occurred_at AS at,interval_end AS upper,kind,detail FROM practice_event e "
        "WHERE player=? AND id IN (" + ','.join('?' for _ in ids) + ") "
        "AND kind IN ('play','goal','gold','growth-pb','growth-crown') "
        "AND json_extract(detail,'$.current_observation.binding')=? AND " + practice_revision.current(),
        (grant.player_id, *ids, grant.binding_observation)).fetchall()
    rows = [row for row in rows if row['kind'] != 'play' or
            json.loads(row['detail'])['current_observation']['record'].get('stage_cnt') == 1]
    if not rows:
        return old
    found = _moments(_verified(conn, grant, now, rows, catalog, start, end))
    if not found:
        return old
    amended = dict(old, moments=_distinct(found, 3 if kind == 'month' else 1),
                   notes=[dict(at=now, checked=True)])
    if kind == 'month' and not old['changes']:
        amended['changes'] = _changes(found)
    conn.execute('UPDATE makina_review SET payload=?,updated_at=?,revision=revision+1 '
                 'WHERE player=? AND kind=? AND start_at=?', (encode(amended), now, grant.player_id, kind, start))
    return amended


def _revise(conn, grant, kind, start, now, catalog, *, writing=True):
    """Append facts that arrived after the letter was written. The same facts change nothing."""
    player = grant.player_id
    row = conn.execute('SELECT * FROM makina_review WHERE player=? AND kind=? AND start_at=?',
                       (player, kind, start)).fetchone()
    end, old = row['end_at'], json.loads(row['payload'])
    basis = _basis(conn, player, start, end)[1]
    if basis == row['basis']:
        return _empty_highlight(conn, grant, kind, start, end, now, catalog, old) if writing else old
    if not writing:
        # A late correction between preview and transport must not
        # leave an outdated card available from this read-only view.
        return None
    rows, unsure = _collect(conn, player, start, end)
    known = set(old['ids'])
    withdrawn = bool(known.difference(fact['id'] for fact in rows))
    fresh = [fact for fact in rows if fact['id'] not in known]
    total = _counts(rows, unsure)
    if not withdrawn and not fresh and total == old['total']:
        # A neighbouring month's fact moved the digest, nothing in this review did.
        conn.execute('UPDATE makina_review SET basis=? WHERE player=? AND kind=? AND start_at=?',
                     (basis, player, kind, start))
        return old
    body, found = _body(conn, grant, kind, rows, unsure, start, end, now, catalog)
    added = _moments(_verified(conn, grant, now, fresh, catalog, start, end))
    note = dict(at=now, plays=sum(fact['kind'] == 'play' for fact in fresh),
                moment=(added or [None])[0], **{key: total[key] - old['total'][key] for key in total})
    if withdrawn:
        # Never keep a disproved highlight, self-selected shortcut or
        # numerical claim in an older postscript. The letter retains its
        # number, period and the unaffected original suggestions.
        advice = [item for item in old['next'] if item['chart'] in catalog and (
                  not item.get('play') or item['play'] in body['ids'])]
        turn = conn.execute('SELECT COUNT(*) FROM makina_review WHERE player=? AND kind=?', (player, kind)).fetchone()[0]
        words = _words(conn, player, kind, _facts(kind, total, found, body, catalog), now, turn,
                       latest=end == _span(kind, now)[0], advice=advice, catalog=catalog)
        payload = dict(old, **body, **words, next=advice)
        if payload['story'] in KEEPSAKE_PAGES.values() or payload['story'] in ('letter/quiet_week', 'letter/return'):
            payload['story'] = ''
        note.update(moment=None, revised=True)
    elif not old['ids']:
        # An empty envelope gets its first real content, still marked as a later addition.
        turn = conn.execute('SELECT COUNT(*) FROM makina_review WHERE player=? AND kind=?', (player, kind)).fetchone()[0]
        facts = _facts(kind, total, found, body, catalog)
        payload = {**old, **body, **_words(conn, player, kind, dict(facts, revised=True), now, turn,
                                           latest=end == _span(kind, now)[0], catalog=catalog)}
        if payload['story'] in ('letter/quiet_week', 'letter/return'):
            payload['story'] = ''
        note['moment'] = None
    elif kind == 'month':
        payload = _amend_month(old, body, catalog)
    else:
        payload = dict(old, ids=body['ids'])
    payload.update(total=total, notes=[note] if withdrawn else [*old['notes'], note])
    conn.execute('UPDATE makina_review SET basis=?,payload=?,updated_at=?,revision=revision+1 '
                 'WHERE player=? AND kind=? AND start_at=?', (basis, encode(payload), now, player, kind, start))
    return payload


def _order(conn, player, kind):
    """Starts in the order they were written: a letter keeps its number for good."""
    return [row[0] for row in conn.execute('SELECT start_at FROM makina_review WHERE player=? AND kind=? '
                                           'ORDER BY created_at,start_at', (player, kind))]


def _candidate_periods(conn, player, kind, current):
    """Seek unopened periods from small week buckets. Only _collect can authorize a claim."""
    for name, in conn.execute("SELECT name FROM makina_progress WHERE player=? AND kind='week'", (player,)):
        week = int(name)
        if week < current:
            yield _span(kind, week)
            if kind == 'month':
                yield _month(week + WEEK - 1)
    # A verified interval can fit inside a month without a reward week.
    # Read only that index range, grouped by local date. An interval
    # straddling a calendar edge never becomes practice on its first day.
    for lower, upper in conn.execute(
            "SELECT DISTINCT (interval_start+28800)/86400,(interval_end+28800)/86400 FROM practice_event "
            "WHERE player=? AND reward_week IS NULL AND kind<>'correction' "
            "AND interval_start IS NOT NULL AND interval_end<?", (player, current)):
        span = _span(kind, lower * DAY - 28800)
        if upper * DAY - 28800 < span[1]:
            yield span


def _missing_periods(conn, player, kind, now):
    """Read-only eligibility shared by the home indicator and the review writer."""
    current = _span(kind, now)[0]
    last = _span(kind, current - 1)
    created = conn.execute('SELECT created_at FROM player WHERE player=?', (player,)).fetchone()[0]
    held = dict(conn.execute('SELECT start_at,created_at FROM makina_review WHERE player=? AND kind=?', (player, kind)))
    # Letter numbers are ordered by (created_at, start_at). Inserting
    # older periods into a batch that has already been shown would move
    # existing buttons and previews. Revisions still run on every request.
    if held and max(held.values()) >= now:
        return
    # Even a quiet week receives a letter when the player has joined by its end.
    # Decide this common case without inspecting any practice records on home.
    if created < last[1] and last[0] not in held:
        yield (*last, None)
    for start, end in sorted(set(_candidate_periods(conn, player, kind, current)), reverse=True):
        if start in held or end > current or ((start, end) == last and created < last[1]):
            continue
        readings = _collect(conn, player, start, end)
        if (start, end) == last or readings[0]:
            yield start, end, readings


def _catch_up(conn, grant, kind, now, catalog):
    from itertools import islice
    last = _span(kind, now)[0]
    missing = list(islice(_missing_periods(conn, grant.player_id, kind, now), CATCH_UP))
    for start, end, readings in reversed(missing):
        readings = readings or _collect(conn, grant.player_id, start, end)
        _write(conn, grant, kind, start, end, now, catalog, readings, latest=end == last)


def unread_week(conn, player, now, *, include_unwritten=True):
    """An acknowledged letter is read. Pre-launch weeks never light the new-letter button."""
    current = week_start(now)
    if current <= ANCHOR:
        return None
    # A review may exist after failed delivery or because another week was opened.
    held = [row[0] for row in conn.execute(
        "SELECT start_at FROM makina_review WHERE player=? AND kind='week' AND start_at>=? AND end_at<=? "
        "ORDER BY start_at DESC", (player, ANCHOR, current))]
    opened = {row[0] for row in conn.execute(
        "SELECT DISTINCT subject FROM makina_visit WHERE player=? AND page='回信' AND kind IN ('visit','unidentified') "
        "AND delivered_at>=? AND subject LIKE ?", (player, ANCHOR + WEEK, 'week/%'))}
    newest = next((week for week in held if f'week/{week}' not in opened), None)
    if include_unwritten and newest != current - WEEK:
        pending = next(_missing_periods(conn, player, 'week', now), None)
        if pending and pending[0] >= ANCHOR and (not newest or pending[0] > newest):
            return pending[0]
    return newest


def act(conn, grant, command, now, *, receipt=None):
    if command.verb.startswith('r2.list_'):
        return checklist.act(conn, grant, command, now, receipt=receipt)
    if command.verb != 'r2.review':
        raise ValueError('未知回信操作')
    kind, player = KINDS[command.page_name], grant.player_id
    catalog = grant.display_charts
    if command.preference == '新回信' and now < ANCHOR + WEEK:
        return 'all_read'
    _catch_up(conn, grant, kind, now, catalog)
    if command.preference == '新回信':
        start = unread_week(conn, player, now, include_unwritten=False)
        if start is None:
            return 'all_read'
        _revise(conn, grant, kind, start, now, catalog)
        return f'review/{start}'
    order = _order(conn, player, kind)
    if not order:
        return 'unwritten'
    if command.number and command.number > len(order):
        return 'missing'
    start = order[command.number - 1] if command.number else max(order)
    body = _revise(conn, grant, kind, start, now, catalog)
    if kind == 'month' and body['total']['charts'] >= ENOUGH:
        # The comparison quotes the previous report even if the player
        # didn't open that page again after the last score publication.
        previous = _month(start - 1)[0]
        if previous in order:
            _revise(conn, grant, kind, previous, now, catalog)
    return f'review/{start}'


# Reading

def _nickname(conn, player):
    row = conn.execute("SELECT value FROM makina_setting WHERE player=? AND name='nickname'", (player,)).fetchone()
    return safe_name(row[0]) if row else ''


def _open_targets(conn, grant, advice, catalog, now):
    """What each suggestion of an old letter means today: 'open', 'listed', 'done' or 'gone'."""
    if not advice:
        return {}
    player = grant.player_id
    result = {}
    plays = [item['play'] for item in advice if item.get('play')]
    current = practice_choices.verified(conn, grant, now, plays)
    listed, stale = checklist.selections(conn, grant, now, current.values())
    for item in advice:
        if play := item.get('play'):
            chart = item['chart']
            result[f'p{play}'] = ('gone' if chart not in catalog or current.get(play) != chart else
                                  'listed' if chart in listed and chart not in stale else 'open')
    ids = [item['target'] for item in advice if item['target']]
    if not ids:
        return result
    marks = ','.join('?' for _ in ids)
    rows = {row['id']: row for row in conn.execute(
        f'SELECT id,status FROM practice_target WHERE player=? AND id IN ({marks})', (player, *ids))}
    choices = goal_suggestions.by_id(conn, grant, now, ids, catalog)
    facts = goal_rewards.display_facts(conn, player, targets=set(ids)) or ()
    golden = {fact['target'] for fact in facts if fact['gold']}
    for item in advice:
        if not item['target']:
            continue
        row = rows.get(item['target'])
        choice = choices.get(item['target'])
        result[item['target']] = (
            'done' if item['target'] in golden or row and row['status'] == 'completed' and item['line'] == '普通目标' else
            'gone' if not choice or choice.chart != item['chart'] else
            'listed' if listed.get(item['chart']) == item['target'] else 'open')
    return result


def attach(conn, grant, state, command, now):
    outcome = state.get('collection_outcome') or ''
    if command.page_name == '自主练习':
        catalog = grant.display_charts
        return practice_choices.choices(conn, grant, now, catalog, command.page)
    if command.page_name not in KINDS:
        result = dict(checklist.attach(conn, grant, now), outcome=outcome, bond=state['profile']['bond_level'], now=now)
        done = sum(row['outcome'] in ('played', 'done', 'reached', 'gold') and not row['gone']
                   for row in result['rows'])
        scene = 'checklist_done' if done else '' if result['rows'] else 'checklist_empty'
        if scene:
            # 'all' says every song was played, so an old score that arrived late is not enough.
            facts = dict(done=done, all=done == len(result['rows']) and
                         all(row['outcome'] != 'played' for row in result['rows']))
            line = voice.choose(scene, facts if done else {}, result['bond'], now,
                                visits.history(conn, grant.player_id, now).copies)
            result['line'] = line.say(facts)
            state['visit_trace'] = dict(copy_id=line.id)
        return result
    kind, player = KINDS[command.page_name], grant.player_id
    order = _order(conn, player, kind)
    start = int(outcome.partition('/')[2]) if outcome.startswith('review/') else None
    if start is None:
        return dict(kind=kind, outcome=outcome, count=len(order), now=now)
    row = conn.execute('SELECT * FROM makina_review WHERE player=? AND kind=? AND start_at=?',
                       (player, kind, start)).fetchone()
    payload = json.loads(row['payload'])
    ranks = {value: number for number, value in enumerate(order, 1)}
    timeline = sorted(order)
    place = timeline.index(start)
    keys = [key for item in payload['moments'] for key in item.get('keys', ())]
    memories = {}
    if keys:
        memories = dict(conn.execute(
            'SELECT memory_key,number FROM personal_memory WHERE player=? AND memory_key IN ('
            + ','.join('?' for _ in keys) + ')', (player, *keys)).fetchall())
    previous = None
    if kind == 'month':
        before = conn.execute("SELECT payload FROM makina_review WHERE player=? AND kind='month' AND end_at=?",
                              (player, start)).fetchone()
        previous = json.loads(before[0])['total']['charts'] if before else None
    basis = dict(revision=row['revision'])
    if kind == 'week':
        # A subsequent correction may withdraw an item from this letter.
        # Keep the two original pointers (or the known empty list) on the ACK.
        basis['choices'] = [f"p{item['play']}" if item.get('play') else item['target'] for item in payload['next']]
    state['visit_trace'] = dict(copy_id=(payload['copies'] or [''])[0], basis=basis)
    return dict(kind=kind, outcome=outcome, start=start, end=row['end_at'], written=row['created_at'], body=payload,
                number=ranks[start], older=ranks[timeline[place - 1]] if place else None,
                newer=ranks[timeline[place + 1]] if place + 1 < len(timeline) else None, previous=previous,
                enough=ENOUGH, story=story_book.STORIES.get(payload.get('story')), nickname=_nickname(conn, player), memories=memories, now=now,
                targets=_open_targets(conn, grant, payload['next'],
                                      grant.display_charts, now))


def prepare_share(conn, grant, kind, number, now):
    """Check the numbered letter even if sharing is the first action after a correction."""
    return share_card(conn, grant, kind, number, now, writing=True)


def share_card(conn, grant, kind, number, now, *, writing=False):
    """The week's one moment and its counts. No nickname, suggestion or letter number leaves with it."""
    order = _order(conn, grant.player_id, 'week')
    if kind != '回信' or not number or number > len(order):
        return None
    start = order[number - 1]
    catalog = grant.display_charts
    body = _revise(conn, grant, 'week', start, now, catalog, writing=writing)
    if not body or not body['total']['charts']:
        return None
    return view.share(start, start + WEEK, body, catalog, keepsakes.frame(conn, grant.player_id))


def subject(command, state):
    data = state.get('feature') or {}
    if command.page_name == '自主练习':
        return 'recent'
    if command.page_name in KINDS:
        return f"{data['kind']}/{data['start']}" if data.get('start') else ''
    return state.get('list_subject', 'list')


def project(data, state, catalog):
    if 'self_page' in data:
        return view.project_self(data, catalog)
    return view.project_review(data, catalog) if 'kind' in data else view.project_list(data, catalog)


def _opened(conn, player, page, since, topic=None):
    query = "SELECT 1 FROM makina_visit WHERE player=? AND kind IN ('visit','unidentified') AND delivered_at>=? AND page=?"
    args = [player, since, page]
    if topic:
        query += ' AND subject=?'
        args.append(topic)
    return conn.execute(query + ' LIMIT 1', args).fetchone() is not None


def _practised(conn, player, start, end):
    # Whole weeks inside the period: never promise a letter about a border week.
    # Match the natural week index even for an empty month. LIMIT alone
    # can favour scanning the account's entire history for a first match.
    index = '' if getattr(conn, 'postgres', False) else ' INDEXED BY practice_event_week'
    return conn.execute("SELECT 1 FROM practice_event e" + index +
                        " WHERE player=? AND reward_week>=? AND reward_week<=? AND kind='play' "
                        "AND " + practice_revision.current() + " "
                        "ORDER BY reward_week,id LIMIT 1", (player, start, end - WEEK)).fetchone() is not None


def hints(conn, grant, state, now):
    player = grant.player_id
    count, unfinished, newest = checklist.status(conn, grant, now)
    if newest and not _opened(conn, player, '清单', newest):
        yield Hint(70, '练习清单里的歌有新成绩了。', '看看清单', 'makina 清单')
    start = week_start(now)
    if 'companion' in state:
        if state['companion'].get('unread'):
            # The unread key is always visible. Keep the date-specific memory above this hint.
            yield Hint(59, '有一封回信等你拆开。', '新回信', 'makina 新回信')
    elif _practised(conn, player, start - WEEK, start) and not _opened(
            conn, player, '回信', start, f'week/{start - WEEK}'):
        yield Hint(65, '上周的回信已经准备好了。', '打开回信', 'makina 回信')
    month = _month(now)[0]
    last = _month(month - 1)
    if now < month + WEEK and _practised(conn, player, *last) and not _opened(
            conn, player, '月报', month, f'month/{last[0]}'):
        yield Hint(55, f'{datetime.fromtimestamp(last[0], SHANGHAI).month} 月的月报可以看了。', '打开月报', 'makina 月报')
    if count and unfinished and not newest:
        yield Hint(45, f'练习清单里还有 {unfinished} 首。', '查看清单', 'makina 清单')
