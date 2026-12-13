"""Compare Bot deliveries with the pinned 0.45.0 selector on identical synthetic pools."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from random import Random
import subprocess
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'tests/makina')]

from test_practice_intensity import candidates, visible
from taiko_bot.portfolio import batch_selection, practice_preferences

M0 = '2e7e448ae712528668c4492928491f76ea9856e1'


def frozen(name, checksum):
    path = f'taiko_bot/portfolio/{name}.py'
    source = subprocess.check_output(['git', 'show', f'{M0}:{path}'], cwd=ROOT)
    if sha256(source).hexdigest() != checksum:
        raise ValueError(f'Unexpected M0 source for {name}')
    mod = ModuleType('taiko_bot.portfolio.m0_' + name)
    mod.__package__ = 'taiko_bot.portfolio'
    exec(compile(source, path, 'exec'), mod.__dict__)
    return mod


def record(totals, counts):
    low, mid, high = totals
    if low > mid or mid > high:
        counts['reversed'] += 1
    elif low < mid < high:
        counts['strict'] += 1
    else:
        counts['tie'] += 1


def replay(*, chart_bound=False):
    old = frozen('batch_selection', '5487e796d47a27d0b4c13940f11ec4d9d632a10f463cafec27ed05caf63562ac')
    old.practice_preferences = frozen('practice_preferences',
                                      '84136697a399f0989c9a5a965f49c5bdfd8d96873ad76715fcf6545a38ec4ef6')
    rng = Random(485)
    charts = Random(941)
    print('Chart conflicts' if chart_bound else 'Original demand fixture')
    selectors = {'M0': old.select_display, 'candidate': batch_selection.select_display}
    stats = {key: (Counter(), Counter()) for key in selectors}
    for case in range(100):
        rows = candidates()
        for a in rows:
            a['family'] = 'f' + str(rng.randrange(55))
            n = a['demand']
            if chart_bound:
                # Ordering by any single input will disagree with another.
                a.update(mainConstant=charts.uniform(1, 14), stars=charts.randint(5, 10),
                         totalNotes=charts.randint(150, 900))
            if a['module'] == 'specialist':
                grade = '巩固' if n <= 20 else '进阶' if n <= 40 else '挑战'
                a['evidence']['details']['fit'] = dict(stage=grade, load=.85 + n*.004)
            if a['module'] == 'flag':
                band = 'Comfort' if n <= 20 else 'Growth' if n <= 40 else 'Stretch'
                a['evidence']['details']['flagChallengeFit']['band'] = band
        rng.shuffle(rows)
        args = dict(lastShown={a['family']: 1 for a in rows[:10]},
                    displayIds=[a['actionId'] for a in rows[:10]],
                    invalidated=[a['actionId'] for a in rows[::17]])
        focus = list(practice_preferences.CONFIG['focus'])[case % 5]
        for label, selector in selectors.items():
            modules, batches = stats[label]
            sheets = visible(deepcopy(rows), focus, selector=selector, **deepcopy(args))
            assert all(len(sheet) == len({a['family'] for a in sheet}) == 16 for sheet in sheets)
            if chart_bound and label == 'candidate':
                for triple in zip(*sheets, strict=True):
                    for field in ('stars', 'mainConstant', 'demand'):
                        values = [a[field] for a in triple]
                        assert values == sorted(values), (case, focus, field)
            metric = 'mainConstant' if chart_bound else 'demand'
            for m in ('pb', 'flag', 'specialist', 'crown'):
                record([sum(a[metric] for a in sheet if a['module'] == m) for sheet in sheets], modules)
            record([sum(a[metric] for a in sheet) for sheet in sheets], batches)
    for label, (modules, batches) in stats.items():
        print(label, 'modules', modules, 'sheets', batches)
    if chart_bound:
        modules, batches = stats['candidate']
        assert not modules['reversed'] and batches['strict'] == 100
    else:
        assert stats['candidate'] == (Counter(strict=400), Counter(strict=100))


if __name__ == '__main__':
    replay()
    replay(chart_bound=True)
