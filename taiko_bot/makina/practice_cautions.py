"""Sparse negative evidence for autonomous practice, shared by settlement and delivery."""
from dataclasses import dataclass

from . import evidence


def _below(item, floor):
    return any(item['record'].get(k) is None or item['record'][k] < v for k, v in floor.items())


class Cautions:
    """Only outstanding resets and disputed scores survive an observation."""

    def __init__(self, state):
        self.floors = dict(state.get('floors', {}))
        self.conflicts = dict(state.get('conflicts', {}))

    def copy(self):
        return Cautions(dict(floors=self.floors, conflicts=self.conflicts))

    def blocks(self, item):
        # A late repair may reintroduce an old high water behind the
        # current cursor. A complete receipt at or above every bound is
        # a valid starting point. It never certifies an earlier attempt.
        floor = self.floors.get(item['chart'])
        return bool(floor and (not evidence._complete_counters(item) or _below(item, floor)))

    def disputed(self, item):
        conflict = self.conflicts.get(item['chart'])
        return conflict is not None and (item['record'].get('high_score') or 0) <= conflict

    def merge(self, earlier):
        # Recovered intervals may precede the live cursor by weeks. Only
        # raise the minimum, never erase a more recent negative observation.
        for chart, floor in earlier.floors.items():
            combined = dict(self.floors.get(chart, {}))
            for field, value in floor.items():
                combined[field] = max(value, combined.get(field, 0))
            self.floors[chart] = combined
        for chart, score in earlier.conflicts.items():
            self.conflicts[chart] = max(score, self.conflicts.get(chart, 0))

    def save(self, state):
        for key, value in (('floors', self.floors), ('conflicts', self.conflicts)):
            if value:
                state[key] = dict(value)
            else:
                state.pop(key, None)

    def observe(self, previous, current, *, resets=None):
        chart = previous['chart']
        if floor := self.floors.get(chart):
            previous = dict(previous, counterFloor=floor)
        # A restored dispute about an older score cannot downgrade
        # a newer verified best already present at this boundary.
        if self.disputed(previous):
            previous = dict(previous, scoreConflict=True)
        if previous['source'] == 'hiroba' and evidence._complete_counters(previous):
            start, captured, end = (evidence.source_time(previous.get(key))
                                    for key in ('captureStart', 'lastPlayAt', 'syncedAt'))
            if start and captured and end and start <= captured <= end:
                previous = dict(previous, freshChartSnapshot=True)
        advanced = evidence.advance(previous, current)
        if (resets is not None and advanced.get('counterResetSequence') == current['sequence']
                and evidence._child(previous, current)):
            resets.setdefault(chart, []).append((current['sequence'], current['publication']))
        floor = advanced.get('counterFloor', {})
        if previous.get('state') == 'ambiguous' or current.get('state') == 'ambiguous':
            floor = dict(floor, stage_cnt=max(1, floor.get('stage_cnt', 0)))
        if _below(current, floor):
            self.floors[chart] = floor
        else:
            self.floors.pop(chart, None)
        score = current['record'].get('high_score') or 0
        if advanced.get('scoreConflict') and score:
            self.conflicts[chart] = max(score, self.conflicts.get(chart, 0))
        elif score > self.conflicts.get(chart, 0):
            self.conflicts.pop(chart, None)
        return previous


@dataclass(frozen=True)
class Recovered:
    """Repaired intervals, their adverse bounds and subsequent changes on affected charts."""

    _bounds: tuple
    edges: tuple
    _following: tuple
    _scope: tuple
    _resets: dict

    @property
    def start(self):
        return self._bounds[0][0]['sequence'] if self._bounds else self._following[0][0]['sequence']

    @property
    def end(self):
        return self._bounds[-1][0]['end'][0] if self._bounds else self._following[-1][1]['sequence']

    @property
    def negative_only(self):
        return any(checkpoint.get('negative_only') for checkpoint, _ in self._bounds)

    def following(self):
        return self._following

    def constrain(self, cursor):
        """A later goal cannot restart from a count disproved by the restored source."""
        sequence = cursor['sequence']
        if (cursor['player'], cursor['source'], cursor['binding']) != self._scope:
            return cursor
        for checkpoint, cautions in self._bounds:
            end, publication, _ = checkpoint['end']
            if sequence < end or sequence == end and cursor['publication'] != publication:
                break
            cursor = self._constrain(cursor, cautions, end)
        # The cursor may already be back at or above the old count by
        # the time its missing page returns. Apply the last real reset,
        # including the first return to that count, up to this exact ACK.
        for reset, publication in reversed(self._resets.get(cursor['chart'], ())):
            if sequence > reset or sequence == reset and cursor['publication'] == publication:
                if reset > cursor.get('counterResetSequence', 0):
                    cursor = dict(cursor, counterResetSequence=reset)
                break
        return cursor

    @staticmethod
    def _constrain(cursor, cautions, end):
        chart = cursor['chart']
        if floor := cautions.floors.get(chart):
            merged = dict(cursor.get('counterFloor', {}))
            for field, value in floor.items():
                merged[field] = max(value, merged.get(field, 0))
            cursor = dict(cursor, counterFloor=merged,
                          counterResetSequence=max(end, cursor.get('counterResetSequence', 0)))
        if cautions.disputed(cursor):
            cursor = dict(cursor, scoreConflict=True)
        return cursor
