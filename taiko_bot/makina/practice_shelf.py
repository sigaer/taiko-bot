"""Hold only the receipt bounds of changed courses with inconclusive shelf evidence."""
from collections import defaultdict
from dataclasses import dataclass

from . import practice_windows
from .practice_cautions import Cautions


@dataclass(frozen=True)
class Review:
    resolved: tuple = ()
    windows: tuple = ()
    retry: bool = False


def _pointer(row):
    return [row['sequence'], row['publication'], row['scoreObject']]


def hold(state, previous, current, conflict):
    """Keep one range per affected course, even after many intervening plays."""
    chart = current['chart']
    held = state.setdefault('shelf', {})
    item = held.get(chart)
    if not item or previous['sequence'] < item['lower'][0]:
        held[chart] = dict(lower=_pointer(previous), upper=item['upper'] if item else _pointer(current),
                           floor=previous.get('counterFloor'), conflict=conflict,
                           incomplete=bool(state.get('gap') or state.get('pending')))
    if current['sequence'] > held[chart]['upper'][0]:
        held[chart]['upper'] = _pointer(current)


def prepare(grant, state):
    """Resolve a confirmed removal without replay. Recheck restored ranges under today's lease."""
    held = state.get('shelf', {})
    if not held:
        return Review()
    resolved, windows = [], []
    retry = False
    groups = defaultdict(list)
    for chart, item in held.items():
        if chart in grant.eligible:
            groups[tuple(item['lower']), tuple(item['upper'])].append(chart)
        elif chart not in grant.uncertain_charts:
            resolved.append(chart)
    for (lower, upper), charts in sorted(groups.items()):
        start = dict(zip(('sequence', 'publication', 'object'), lower, strict=True))
        window = practice_windows.read(grant, start, end=upper, courses=frozenset(charts))
        if window.retry:
            retry = True
            continue
        resolved.extend(charts)
        if window.gap:
            continue
        cautions = Cautions({})
        for chart in charts:
            if floor := held[chart]['floor']:
                cautions.floors[chart] = floor
            if conflict := held[chart]['conflict']:
                cautions.conflicts[chart] = conflict
        windows.append((window, cautions, upper[1]))
    return Review(tuple(resolved), tuple(windows), retry)
