"""Interfaces for the two revised modules on the existing frozen PlayerSnapshot.

stimulus_p2.prepare(sequence_path, charts) returns {chart_id: ChartStimulus}.
specialist_p2.prepare(current, rating_path, v2_csv, charts, *, legacy_by_dimension,
                      recent_changes, stimuli, feedback) builds snapshot.context['specialist_p2'].
achievement_p2.prepare(snapshot, *, records, songs_dir, feedback) builds
snapshot.context['achievement_p2']. Both generators return the existing ModuleResult.
Feedback is a chart-indexed tuple of RoundOneAction records. It is an independent
Owner observation, never a proxy for chart structure, personal capacity or eligibility.
"""
from dataclasses import dataclass, field
from typing import Mapping

from .contracts import freeze


@dataclass(frozen=True)
class RoundOneAction:
    module: str
    kind: str
    status: str
    goal: Mapping
    note: str = ''

    def __post_init__(self):
        object.__setattr__(self, 'goal', freeze(self.goal))


@dataclass(frozen=True)
class DimensionStimulus:
    supported: bool
    duration: float  # seconds in qualifying sections
    coverage: float  # share of active time in [0,1]
    description: str
    metrics: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, 'metrics', freeze(self.metrics))


@dataclass(frozen=True)
class ChartStimulus:
    chart_id: str
    source_hash: str
    status: str  # available, unavailable
    dimensions: Mapping[str, DimensionStimulus]  # stamina, speed, rhythm, complex
    metrics: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, 'dimensions', freeze(self.dimensions))
        object.__setattr__(self, 'metrics', freeze(self.metrics))
