"""Owner-approved production numbers; each weekly budget freezes its own snapshot."""
from dataclasses import asdict, dataclass
from importlib.resources import files
import json

_RULES = json.loads(files(__package__).joinpath('continuous-rewards.v1.json').read_text(encoding='utf-8'))


@dataclass(frozen=True)
class RewardPolicy:
    version: str = _RULES['version']
    opportunities: int = _RULES['opportunities']
    growth_cap: int = _RULES['growth_cap']
    exp_cap: int = _RULES['exp_cap']
    sand_cap: int = _RULES['sand_cap']
    growth_version: str = _RULES['growth_version']
    approval: str = _RULES['approval']

    def __post_init__(self):
        if type(self.opportunities) is not int or not 1 <= self.opportunities <= 100:
            raise ValueError('无效的周奖励次数')
        if (self.growth_cap, self.exp_cap, self.sand_cap) != (100, 100, 80):
            raise ValueError('必须保留已批准的成长、经验和星砂上限')
        if self.growth_version != 'fixed-weekly-opportunities/1':
            raise ValueError('不支持的历史成长映射版本')

    def growth(self, count):
        return self.growth_cap * min(self.opportunities, max(0, count)) // self.opportunities

    def snapshot(self):
        return asdict(self)

    @classmethod
    def from_snapshot(cls, raw):
        # Earlier review snapshots are immutable historical data, never rewritten.
        # Their known mapping is identical; do not inherit new live numeric values.
        return cls(version=raw['version'], opportunities=raw['opportunities'], growth_cap=raw['growth_cap'],
                   exp_cap=raw['exp_cap'], sand_cap=raw['sand_cap'],
                   growth_version=raw.get('growth_version', 'fixed-weekly-opportunities/1'),
                   approval=raw.get('approval', raw.get('review_status', 'historical')))
