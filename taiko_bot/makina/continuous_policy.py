"""Explicit review-only economy candidate; production rules.v1.json stays immutable."""
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class CandidatePolicy:
    version: str = 'makina.continuous-candidate/1'
    opportunities: int = 12
    growth_cap: int = 100
    exp_cap: int = 100
    sand_cap: int = 80
    review_status: str = 'candidate'

    def __post_init__(self):
        if type(self.opportunities) is not int or not 1 <= self.opportunities <= 100:
            raise ValueError('无效的候选奖励次数')
        if (self.growth_cap, self.exp_cap, self.sand_cap) != (100, 100, 80):
            raise ValueError('候选必须保留现有成长、经验和星砂上限')

    def growth(self, count):
        return self.growth_cap * min(self.opportunities, max(0, count)) // self.opportunities

    def snapshot(self):
        return asdict(self)
