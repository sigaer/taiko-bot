"""One short-lived row index per authorized native score document."""
from collections import defaultdict
from dataclasses import dataclass, field
from types import MappingProxyType

from taiko_bot.portfolio.outcomes import CUMULATIVE, row_chart_id


@dataclass(frozen=True, slots=True)
class ChartRows:
    """Remember positions only. Conflicting rows still reach the evidence validator."""

    document: dict = field(repr=False)
    positions: MappingProxyType = field(init=False, repr=False)

    def __post_init__(self):
        positions = defaultdict(list)
        for index, row in enumerate(self.document['songs']):
            if key := row_chart_id(row):
                positions[key].append(index)
        index = MappingProxyType({key: tuple(items) for key, items in positions.items()})
        object.__setattr__(self, 'positions', index)

    def select(self, charts):
        songs = self.document['songs']
        return dict(_meta=self.document.get('_meta'),
                    songs=[songs[i] for chart in charts for i in self.positions.get(chart, ())])

    def counters(self):
        songs = self.document['songs']
        return {key: tuple(songs[indices[-1]].get(field) for field in CUMULATIVE)
                for key, indices in self.positions.items()}
