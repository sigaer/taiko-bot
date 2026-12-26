"""Sparse negative evidence for autonomous practice, shared by settlement and delivery."""
from dataclasses import dataclass

from . import evidence


class Cautions:
    """Only outstanding resets and disputed scores survive an observation."""

    def __init__(self, state):
        self.floors = dict(state.get('floors', {}))
        self.conflicts = dict(state.get('conflicts', {}))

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

    def propagate(self, pending, end):
        """Earlier repairs are also evidence for the start of a later retry."""
        if not (self.floors or self.conflicts):
            return
        for checkpoint in pending:
            if checkpoint['sequence'] < end:
                continue
            later = Cautions(checkpoint)
            later.merge(self)
            later.save(checkpoint)

    def observe(self, previous, current):
        chart = previous['chart']
        if floor := self.floors.get(chart):
            previous = dict(previous, counterFloor=floor)
        # A restored dispute about an older score cannot downgrade
        # a newer verified best already present at this boundary.
        if chart in self.conflicts and (previous['record'].get('high_score') or 0) <= self.conflicts[chart]:
            previous = dict(previous, scoreConflict=True)
        if previous['source'] == 'hiroba' and evidence._complete_counters(previous):
            start, captured, end = (evidence.source_time(previous.get(key))
                                    for key in ('captureStart', 'lastPlayAt', 'syncedAt'))
            if start and captured and end and start <= captured <= end:
                previous = dict(previous, freshChartSnapshot=True)
        advanced = evidence.advance(previous, current)
        floor = advanced.get('counterFloor', {})
        if previous.get('state') == 'ambiguous' or current.get('state') == 'ambiguous':
            floor = dict(floor, stage_cnt=max(1, floor.get('stage_cnt', 0)))
        if any(current['record'].get(k) is None or current['record'][k] < v for k, v in floor.items()):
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
    """One repaired interval, its adverse bounds and subsequent changes on those charts."""

    start: int
    end: int
    edges: tuple
    cautions: Cautions
    negative_only: bool
    _end_publication: str
    _scope: tuple
    _following: tuple

    def following(self):
        return self._following

    def constrain(self, cursor):
        """A later goal cannot restart from a count disproved by the restored source."""
        sequence = cursor['sequence']
        if (sequence < self.end or sequence == self.end and cursor['publication'] != self._end_publication
                or (cursor['player'], cursor['source'], cursor['binding']) != self._scope):
            return cursor
        chart = cursor['chart']
        if floor := self.cautions.floors.get(chart):
            merged = dict(cursor.get('counterFloor', {}))
            for field, value in floor.items():
                merged[field] = max(value, merged.get(field, 0))
            cursor = dict(cursor, counterFloor=merged,
                          counterResetSequence=max(self.end, cursor.get('counterResetSequence', 0)))
        conflict = self.cautions.conflicts.get(chart)
        if conflict and (cursor['record'].get('high_score') or 0) <= conflict:
            cursor = dict(cursor, scoreConflict=True)
        return cursor
