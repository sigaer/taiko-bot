"""Explicit display DTOs. No score identity, source object or ledger row crosses this boundary."""
from dataclasses import dataclass
from ..reason_codes import NoticeCode, ReasonCode


@dataclass(frozen=True, slots=True)
class ChartDisplay:
    name: str = ''
    difficulty: str = ''
    stars: int | None = None


@dataclass(frozen=True, slots=True)
class PracticeDisplay:
    number: int
    category: str
    status: str
    chart: ChartDisplay
    goal: str
    condition: str
    recommended: bool
    growth: int
    feedback: ReasonCode = ReasonCode.NONE
    exposure_eligible: bool = False
    level: str = '成长训练'


@dataclass(frozen=True, slots=True)
class ProfileDisplay:
    level: int
    experience: int
    progress: int
    needed: int | None
    sand: int
    bond_level: int
    bond: int
    bond_progress: int
    bond_needed: int | None


@dataclass(frozen=True, slots=True)
class WeekDisplay:
    start: str
    end: str
    growth: int
    stage: int
    available_stages: int
    phase: str


@dataclass(frozen=True, slots=True)
class RewardDisplay:
    date: str
    label: str
    growth: int = 0
    experience: int = 0
    sand: int = 0
    bond: int = 0
    chart: ChartDisplay | None = None


@dataclass(frozen=True, slots=True)
class HistoryDisplay:
    date: str
    description: str
    chart: ChartDisplay | None = None


@dataclass(frozen=True, slots=True)
class NoticeDisplay:
    code: NoticeCode = NoticeCode.NONE
    reason: ReasonCode = ReasonCode.NONE
    completed: int = 0


@dataclass(frozen=True, slots=True)
class StageDisplay:
    name: str
    threshold: int
    unlocked: bool
    inherited: bool
    title: str


@dataclass(frozen=True, slots=True)
class FamilyDisplay:
    number: int
    name: str
    theme: str
    rule: str
    unit: str
    progress: int
    stages: tuple[StageDisplay, ...]


@dataclass(frozen=True, slots=True)
class TitleDisplay:
    number: int
    name: str
    description: str
    price: int | None
    acquired: str
    equipped: bool


@dataclass(frozen=True, slots=True)
class CollectionDisplay:
    families: tuple[FamilyDisplay, ...] = ()
    titles: tuple[TitleDisplay, ...] = ()
    feedback: str = ''
    announcement: str = ''
    needs_review: bool = False


@dataclass(frozen=True, slots=True)
class ScreenDisplay:
    page: str
    page_index: int
    selected_practice: int | None
    profile: ProfileDisplay
    week: WeekDisplay
    practices: tuple[PracticeDisplay, ...]
    rewards: tuple[RewardDisplay, ...]
    history: tuple[HistoryDisplay, ...]
    rewards_total: int
    history_total: int
    notice: NoticeDisplay
    focus: str = '均衡'
    intensity: str = '均衡'
    exchanges_left: int = 2
    preference_saved: bool = False
    collection: CollectionDisplay = CollectionDisplay()


@dataclass(frozen=True, slots=True)
class RenderedReply:
    text: str
    controls: tuple[tuple[str, str], ...] = ()
