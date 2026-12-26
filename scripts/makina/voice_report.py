"""Measure 真希奈's lines: coverage, near duplicates and repetition over simulated visits.

    python scripts/makina/voice_report.py            summary
    python scripts/makina/voice_report.py --book     every line, for a read-through
    python scripts/makina/voice_report.py --visible  repetition of delivered text after substitution

Deterministic and local. The visits are synthetic: they show how the selection behaves, not how players feel.
"""
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from itertools import combinations
from pathlib import Path
import random
import re
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from taiko_bot.makina import voice  # noqa: E402
from taiko_bot.makina.release_calendar import ANCHOR  # noqa: E402
from taiko_bot.makina.story_book import STORIES  # noqa: E402

SIMILAR, SAME_FRAME = .4, .85
# Small words carry the frame of a sentence once its nouns and verbs are gone.
FRAME = set('的了是就也都还再先把被在到从和跟不没有会要想能可以这那哪一个下次吧呀啦吗呢我你们什么怎才又只最更很')
START = ANCHOR + 8 * 3600


def plain(text):
    return re.sub(r'\{\w+\}|[^\u4e00-\u9fffA-Za-z0-9]', '', text)


def similarity(a, b):
    """Dice coefficient of the character pairs, without punctuation and variables."""
    pairs = [Counter(zip(plain(text), plain(text)[1:])) for text in (a, b)]
    total = sum(map(Counter.total, pairs))
    return 2 * (pairs[0] & pairs[1]).total() / total if total else 0


def frame(text):
    text = re.sub(r'\{\w+\}', '#', text)
    return re.sub('_+', '_', ''.join(c if c in FRAME or c in '#，。！？、「」《》' else '_' for c in text))


def duplicates(book=voice.BOOK):
    """Pairs for a person to read. A shared frame alone is only reported for longer sentences."""
    frames = {line.id: frame(line.text) for line in book}
    for a, b in combinations(book, 2):
        score = similarity(a.text, b.text)
        if score >= SIMILAR:
            yield score, 'words', a, b
        elif a.scene == b.scene and min(len(frames[a.id]), len(frames[b.id])) >= 10:
            alike = SequenceMatcher(None, frames[a.id], frames[b.id], autojunk=False)
            if alike.quick_ratio() >= SAME_FRAME and alike.ratio() >= SAME_FRAME:
                yield alike.ratio(), 'frame', a, b


def _facts(rng, scene):
    gap = rng.randrange(300, 5000, 100)
    return {'pb': dict(delta='12,400'), 'tiny_pb': dict(delta='600'), 'big_pb': dict(delta='61,000'),
            'practice': dict(play=True), 'near': dict(gap=f'{gap:,}', line='普通目标'),
            'before_session': dict(gap=f'{gap:,}', line='普通目标', title='合成曲'),
            'attempts': dict(before=f'{gap + 3000:,}', gap=f'{gap:,}'),
            'not_yet': dict(play=True, gap=f'{gap:,}', line='普通目标'),
            'gold': dict(gold=True), 'goal': dict(goal=True), 'crown': dict(combo=True), 'clear': dict(clear=True),
            'habit': dict(charts=rng.randrange(3, 12)), 'recall': dict(memory=True, title='合成曲')}.get(scene, {})


LIGHT = ('near', 'time', 'before_session')
RESULTS = (('practice', 30), ('not_yet', 12), ('attempts', 8), ('pb', 14), ('tiny_pb', 9), ('big_pb', 3), ('gold', 7),
           ('goal', 9), ('clear', 4), ('crown', 4))


def visits(rng, days, bond, moments):
    """Scenes in the order the home page would pick them, mirroring companion.py's rotation of light moments."""
    recent, once = [], set()
    for now in moments(rng, days):
        result = rng.random() < .35
        if result:
            scene = rng.choices(*zip(*RESULTS))[0]
        else:
            day = (now + 8 * 3600) // voice.DAY
            keyed = [(name, turn) for name, turn, known in (
                ('habit', (day - 4) // 28, bond >= 3), ('season', day // 30, True)) if known and (name, turn) not in once]
            free = [name for name in LIGHT if name not in recent[-3:] and (name != 'near' or rng.random() < .5)]
            scene = keyed[0][0] if keyed else free[0] if free else 'ordinary'
            once.update(keyed[:1])
        recent.append(scene)
        if scene == 'time':
            scene = voice.time_scene(now) or 'ordinary'
        elif scene == 'season':
            scene = voice.season_scene(now)
        yield now, scene


def often(per_day):
    def moments(rng, days):
        for day in range(days):
            for hour in sorted(rng.sample(range(0, 15), per_day)):
                yield START + day * voice.DAY + hour * 3600
    return moments


def weekly(rng, days):
    for day in range(0, days, 7):
        yield START + (day + rng.randrange(3)) * voice.DAY + rng.randrange(15) * 3600


PATTERNS = {'每天 4 次': often(4), '每天 1 次': often(1), '每周 1 次': weekly}


def rendered_visits(bond, moments, *, days=364, window=voice.WINDOW, seed=7):
    rng, shown = random.Random(seed), []
    for now, scene in visits(rng, days, bond, moments):
        facts = _facts(rng, scene)
        line = voice.choose(scene, facts, bond, now, tuple(shown[:window]))
        yield now, line, line.say(facts)
        shown.insert(0, (line.id, now))


def simulate(bond, moments, **options):
    """[(scene, line id, visits since the same line, days since)], None for a first time."""
    last, result = {}, []
    for count, (now, line, _) in enumerate(rendered_visits(bond, moments, **options)):
        before = last.get(line.id)
        result.append((line.scene, line.id, before and count - before[0], before and (now - before[1]) / voice.DAY))
        last[line.id] = count, now
    return result


def rendered_book(title='雨上がり'):
    """Expose every template as an actual line; use plausible, constant facts so numbers cannot hide repetitions."""
    for line in voice.BOOK:
        facts = dict.fromkeys(line.required, True)
        facts.update(title=title, name='小夏', chapter='第 4 章', charts=6, weeks=3, days=96, years=1, months=7,
                     delta={'tiny_pb': '100', 'big_pb': '28,000'}.get(line.scene, '3,400'), line='普通目标',
                     gap='400', before='4,500', after='7,900', together_days=100, steps=3, goals=2, golds=2,
                     crowns=2, done=2, direction='练复合', practised='节奏', missing='挑战', item='靛蓝夜读',
                     level=line.minimum if line.scene == 'bond' else 30, next_title=title, festival='元旦',
                     recent='昨天', when='2027 年 1 月')
        if line.scene == 'compare':
            facts.update(before='893,000', after='896,400')
        yield line, line.render(facts)


def visible_summary(words):
    """Compare the visible words including numbers, ignoring only spacing and punctuation."""
    last, gaps = {}, []
    for i, text in enumerate(words):
        clean = re.sub(r'[\W_]+', '', text, flags=re.UNICODE)
        if not clean:
            raise ValueError('empty line')
        if clean in last:
            gaps.append(i - last[clean])
        last[clean] = i
    return dict(total=len(last) + len(gaps), distinct=len(last), adjacent=gaps.count(1), nearest=min(gaps, default=None))


def visible_cases(bond):
    """Stress one context at a time. Letter turns use the review selector; chapters follow their period number."""
    from taiko_bot.makina import chapters, correspondence

    for name, pattern in PATTERNS.items():
        yield name, [words for _, _, words in rendered_visits(bond, pattern)]
    # Supply a constant short title and gap even on long runs, so a changed variable can't break a tie.
    for label, scene, facts, count, interval in (
            ('回归', 'return', dict(days=35), 52, 35),
            ('聊天', 'chat', {}, 100, 0),
            ('热身', 'warm', dict(target=True), 100, 0),
            ('休息', 'rest', {}, 100, 0),
            ('自主练习', 'practice', dict(play=True, self_chosen=True, title='雨上がり'), 100, 0),
            ('普通练习', 'practice', dict(play=True), 100, 0),
            ('小幅最佳', 'tiny_pb', dict(self_chosen=True, delta='100'), 100, 1),
            ('装扮商店', 'shop_browse', {}, 100, 0),
            ('兑换', 'shop_bought', dict(item='靛蓝夜读'), 36, 7),
            ('换装', 'equipped', dict(item='靛蓝夜读', palette=True), 36, 1),
            ('周信', 'week_letter_open', dict(charts=6, goals=2, title='雨上がり'), 156, 7),
            ('单谱周信', 'week_letter_open', dict(single=True), 156, 7),
            ('空周', 'week_letter_open', dict(quiet=True), 52, 7),
            ('周信结尾', 'week_letter_close', dict(next_title='雨上がり', gap='400'), 156, 7),
            ('月报', 'month_open', dict(charts=6, title='雨上がり'), 36, 30),
            ('空月', 'month_open', dict(quiet=True), 36, 30),
            ('月报结尾', 'month_close', {}, 36, 30),
            ('季度', 'season_close', dict(records=12, weeks=8), 21, 84),
            ('周年', 'anniversary_letter', dict(records=12, charts=8), 5, 365)):
        shown, words = [], []
        for turn in range(1, count + 1):
            now = START + turn * (interval * voice.DAY or 30)
            if scene in ('season_close', 'anniversary_letter'):
                data = dict(facts, chapter=f'第 {turn} 章', years=turn)
                page = chapters._speak(dict(profile=dict(bond_level=bond)), {}, scene, data, turn)
                words.append(page['voice'])
                continue
            if scene in correspondence.SPARE:
                # Eight prior letters of this kind. All test letters are the newest at the time of writing.
                key, text = correspondence._say(scene, facts, bond, now, tuple(shown[:8]), turn, lambda line: True)
            else:
                line = voice.choose(scene, facts, bond, now, tuple(shown[:voice.WINDOW]))
                key, text = line.id, line.render(facts)
            shown.insert(0, (key, now))
            words.append(text)
        yield label, words


def _summary(rows):
    gaps = sorted(gap for _, _, gap, _ in rows if gap)
    ages = [age for *_, age in rows if age is not None]
    twice = sum(a[1] == b[1] for a, b in zip(rows, rows[1:]))
    alike = sum(voice._alike(voice.INDEX[a[1]].text, voice.INDEX[b[1]].text) for a, b in zip(rows, rows[1:]))
    own = sum(voice.INDEX[row[1]].minimum > 1 for row in rows)
    return dict(visits=len(rows), lines=len({row[1] for row in rows}), twice=twice, alike=alike,
                least=gaps[0] if gaps else 0, middle=int(statistics.median(gaps)) if gaps else 0,
                days=round(min(ages), 1) if ages else 0, own=round(100 * own / len(rows)))


def main():
    if '--visible' in sys.argv:
        print('book', visible_summary(text for _, text in rendered_book()))
        for stage in (1, 3, 6, 10):
            for name, words in visible_cases(stage):
                print(stage, name, visible_summary(words))
        return
    if '--book' in sys.argv:
        for line in voice.BOOK:
            print(line.scene, line.minimum, line.id.rpartition('.')[2], line.text, sep='\t')
        return
    scenes = Counter(line.scene for line in voice.BOOK)
    print(f'{len(voice.BOOK)} lines, {len(scenes)} scenes, {len(STORIES)} stories '
          f'({sum(len(p) for s in STORIES.values() for p in s.paragraphs)} characters)')
    print(' '.join(f'{scene}:{count}' for scene, count in scenes.most_common()))
    print('unlocked at stage', dict(sorted(Counter(line.minimum for line in voice.BOOK).items())))
    ends = Counter(voice.shape(line.text)[1] or '。' for line in voice.BOOK)
    print('endings', {key: f'{100 * n // len(voice.BOOK)}%' for key, n in ends.most_common()})
    found = sorted(duplicates(), key=lambda row: (row[1], -row[0]))
    print(f'\nnear duplicates for review: {len(found)}')
    for score, why, a, b in found:
        print(f'{score:.2f} {why} {a.id} {a.text} | {b.id} {b.text}')
    print('\nyear of visits: pattern, bond, window')
    for name, pattern in PATTERNS.items():
        for bond in (1, 3, 6, 10):
            for window in ((16, voice.WINDOW) if bond in (1, 10) else (voice.WINDOW,)):
                print(name, bond, window, _summary(simulate(bond, pattern, window=window)))
    print('\nper scene, daily visits at stage 6: visits, different lines, least and median visits between repeats')
    by = defaultdict(list)
    for row in simulate(6, PATTERNS['每天 1 次']):
        by[row[0]].append(row)
    for scene, rows in sorted(by.items(), key=lambda pair: -len(pair[1])):
        gaps = [gap for _, _, gap, _ in rows if gap]
        print(scene, len(rows), len({row[1] for row in rows}), min(gaps, default='-'),
              int(statistics.median(gaps)) if gaps else '-')


if __name__ == '__main__':
    main()
