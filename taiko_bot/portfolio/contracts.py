"""Frozen, input-bound contracts for the four independently ranked action pools."""
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from types import MappingProxyType
from typing import Protocol

QUOTAS = MappingProxyType({"pb": 10, "flag": 10, "specialist": 6, "crown": 6})


def freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({k: freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(freeze(v) for v in value)
    return value


def plain(value):
    """Copy a read-only JSON payload for legacy APIs and private reports."""
    if is_dataclass(value):
        return {f.name: plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    return value


@dataclass(frozen=True)
class CohortEvidence:
    local_score: Mapping = field(default_factory=dict)
    agent_score: Mapping = field(default_factory=dict)
    flag: Mapping = field(default_factory=dict)
    crown: Mapping = field(default_factory=dict)

    def __post_init__(self):
        for attr in fields(self):
            object.__setattr__(self, attr.name, freeze(getattr(self, attr.name)))


@dataclass(frozen=True)
class ChartContext:
    chart_id: str
    family: str
    title: str
    course: int
    stars: int
    current_pb: int | None
    record: Mapping  # exact latest Publication row
    evidence: Mapping  # row, decision, prediction, rhythm, personal_rhythm, feature
    cohort: CohortEvidence = field(default_factory=CohortEvidence)

    def __post_init__(self):
        object.__setattr__(self, 'record', freeze(self.record))
        object.__setattr__(self, 'evidence', freeze(self.evidence))


@dataclass(frozen=True)
class PlayerSnapshot:
    publication: str
    fingerprint: str
    catalog_revision: str
    as_of: str
    charts: tuple[ChartContext, ...]  # CN-playable played charts and the eligible legacy specialist shortlist
    context: Mapping  # module-specific precomputed inputs from this same snapshot

    def __post_init__(self):
        object.__setattr__(self, 'charts', tuple(self.charts))
        object.__setattr__(self, 'context', freeze(self.context))


@dataclass(frozen=True)
class EvidenceBundle:
    confidence: str
    summary: str  # player-facing
    details: Mapping = field(default_factory=dict)  # private
    b4: Mapping = field(default_factory=dict)  # original compose_priority input row if applicable

    def __post_init__(self):
        object.__setattr__(self, 'details', freeze(self.details))
        object.__setattr__(self, 'b4', freeze(self.b4))


@dataclass(frozen=True)
class RecommendationLifecycle:
    # Optional machine-verifiable completion predicate on the current Publication.
    field: str = ''
    threshold: int | None = None


@dataclass(frozen=True)
class RecommendationAction:
    module: str
    chart_id: str
    kind: str  # semantic next action, e.g. stable_pb, flag_gold, full_combo
    status: str
    goal: str
    reason: str
    evidence: EvidenceBundle
    lifecycle: RecommendationLifecycle = field(default_factory=RecommendationLifecycle)
    target: int | None = None
    challenge: int | None = None
    weak_dimensions: tuple[str, ...] = ()

    def __post_init__(self):
        object.__setattr__(self, 'weak_dimensions', tuple(self.weak_dimensions))


@dataclass(frozen=True)
class ModuleResult:
    module: str
    candidates: tuple[RecommendationAction, ...]  # ordered, can exceed quota
    diagnostics: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, 'candidates', tuple(self.candidates))
        object.__setattr__(self, 'diagnostics', freeze(self.diagnostics))


class RecommendationModule(Protocol):
    def generate(self, snapshot: PlayerSnapshot) -> ModuleResult: ...


@dataclass(frozen=True)
class RecommendationPortfolio:
    snapshot: PlayerSnapshot
    actions: tuple[RecommendationAction, ...]
    diagnostics: Mapping

    def __post_init__(self):
        object.__setattr__(self, 'actions', tuple(self.actions))
        object.__setattr__(self, 'diagnostics', freeze(self.diagnostics))
