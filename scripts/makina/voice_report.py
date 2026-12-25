"""Measure 真希奈's lines: coverage, near duplicates and repetition over simulated visits.

    python scripts/makina/voice_report.py            summary
    python scripts/makina/voice_report.py --book     every line, for a read-through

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
from taiko_bot.makina.story_book import STORIES  # noqa: E402

SIMILAR, SAME_FRAME = .4, .85
# Small words carry the frame of a sentence once its nouns and verbs are gone.
FRAME = set('的了是就也都还再先把被在到从和跟不没有会要想能可以这那哪一个下次吧呀啦吗呢我你们什么怎才又只最更很')
START = 1_799_020_800  # Monday 2027-01-04 08:00 in Shanghai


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


def simulate(bond, moments, *, days=364, window=voice.WINDOW, seed=7):
    """[(scene, line id, visits since the same line, days since)], None for a first time."""
    rng, shown, last, result = random.Random(seed), [], {}, []
    for count, (now, scene) in enumerate(visits(rng, days, bond, moments)):
        line = voice.choose(scene, _facts(rng, scene), bond, now, tuple(shown[:window]))
        before = last.get(line.id)
        result.append((line.scene, line.id, before and count - before[0], before and (now - before[1]) / voice.DAY))
        last[line.id] = count, now
        shown.insert(0, (line.id, now))
    return result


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
