"""Explicit display DTOs. No score identity, source object or ledger row crosses this boundary."""
from dataclasses import dataclass
from ..reason_codes import NoticeCode, ReasonCode
from .theme import ThemeDisplay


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
    feedback: ReasonCode = ReasonCode.NONE
    exposure_eligible: bool = False
    level: str = '适当'
    started: bool = False
    group: int = 0
    group_size: int = 0
    progress_label: str = ''
    measurement: str = ''
    gold: str = ''
    reward: str = ''
    reference_note: str = ''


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
    verified_charts: int | None = None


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
    experience: int = 0
    sand: int = 0
    bond: int = 0


@dataclass(frozen=True, slots=True)
class ExtraDisplay:
    name: str
    condition: str
    amount: int
    done: bool
    progress: str = ''
    hint: str = ''


@dataclass(frozen=True, slots=True)
class BonusDisplay:
    """The week's goal rewards. levels holds (level, for reaching it, for gold)."""
    levels: tuple[tuple[str, int, int], ...]
    extras: tuple[ExtraDisplay, ...]
    earned: int
    cap: int


@dataclass(frozen=True, slots=True)
class NoticeDisplay:
    code: NoticeCode = NoticeCode.NONE
    reason: ReasonCode = ReasonCode.NONE
    completed: int = 0
    multiple_plays: bool = False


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
    source: str = ''


@dataclass(frozen=True, slots=True)
class MemoryDisplay:
    number: int
    name: str
    date: str
    description: str
    context: str
    companion: str


@dataclass(frozen=True, slots=True)
class CollectionDisplay:
    families: tuple[FamilyDisplay, ...] = ()
    titles: tuple[TitleDisplay, ...] = ()
    feedback: str = ''
    announcement: str = ''
    needs_review: bool = False
    memories: tuple[MemoryDisplay, ...] = ()


@dataclass(frozen=True, slots=True)
class LegacyMetricDisplay:
    name: str
    value: str
    note: str


@dataclass(frozen=True, slots=True)
class LegacyMilestoneDisplay:
    family: str
    name: str
    goal: str
    status: str
    unlocked: bool
    title: str = ''


@dataclass(frozen=True, slots=True)
class LegacyDisplay:
    origin: str = '从本次开始记录履历'
    established: str = ''
    observed: str = ''
    source: str = '来源暂时无法核实'
    comparison: str = ''
    metrics: tuple[LegacyMetricDisplay, ...] = ()
    baseline_metrics: tuple[LegacyMetricDisplay, ...] = ()
    milestones: tuple[LegacyMilestoneDisplay, ...] = ()
    announcement: str = ''
    update: str = ''  # how to send in scores, only while none were read


@dataclass(frozen=True, slots=True)
class GoalDisplay:
    chart: ChartDisplay
    level: str
    reading: str
    ordinary: str
    gold: str
    benefit: str
    number: int | None = None
    focus: str = ''


@dataclass(frozen=True, slots=True)
class MomentDisplay:
    chart: ChartDisplay
    date: str
    result: str
    detail: str
    labels: str
    continues: bool = False
    summary_date: str = ''
    recorded_weeks: int = 0
    self_chosen: bool = False


@dataclass(frozen=True, slots=True)
class CompanionDisplay:
    title: str
    fact: str
    reaction: str
    primary: tuple[str, str] | None
    instruction: str
    options: tuple[GoalDisplay, ...] = ()
    records: tuple[MomentDisplay, ...] = ()
    moment: MomentDisplay | None = None
    topic: str = ''
    update: str = ''
    credits: str = ''
    continue_chart: bool = False
    self_only: bool = False
    unread: bool = False
    pending_history: bool = False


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
    preference_saved: bool = False
    collection: CollectionDisplay = CollectionDisplay()
    legacy: LegacyDisplay = LegacyDisplay()
    continuous: bool = False
    opportunities_used: int = 0
    opportunities_limit: int = 12
    practice_total: int = 0
    bonus: BonusDisplay | None = None
    companion: CompanionDisplay | None = None
    # One feature page's own frozen DTO, and up to two short next things on the home page.
    feature: object | None = None
    hints: tuple[tuple[str, str, str], ...] = ()
    theme: ThemeDisplay = ThemeDisplay()


@dataclass(frozen=True, slots=True)
class Panel:
    label: str
    title: str
    body: str = ''
    status: str = ''
    complete: bool = False
    progress: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class Card:
    title: str
    subtitle: str
    panels: tuple[Panel, ...]
    timeline: bool = False

    def transcript(self):
        blocks = [self.title, self.subtitle]
        for panel in self.panels:
            blocks.append('\n'.join(filter(None, (panel.label, panel.title, panel.status, panel.body))))
        return '\n\n'.join(filter(None, blocks))


@dataclass(frozen=True, slots=True)
class AnonymousPage:
    """Only the reviewed public card crosses the picture boundary."""
    page: str
    feature: object
    theme: ThemeDisplay = ThemeDisplay()
    continuous: bool = False
    companion: None = None


@dataclass(frozen=True, slots=True)
class RenderedReply:
    text: str
    controls: tuple[tuple[str, str], ...] = ()
    card: Card | None = None
    caption: str = ''
    # Set when the page has its own picture layout; the card stays as its text transcript.
    screen: ScreenDisplay | AnonymousPage | None = None
    # The player's in-game name, printed on the picture's top line only.
    player: str = ''
    notices: tuple[str, ...] = ()
    keyboard: tuple[tuple[str, str], ...] | None = None
    heading: str = ''
