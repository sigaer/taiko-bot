"""Select the reviewed production model or the explicitly requested review candidate.

The candidate never writes a second weekly mission plan. Its numeric policy must
be approved before replacing the production default; see the candidate proposal.
"""
import os

from .reward_weeks import SHANGHAI, week_start


def GrowthEngine(db_path, rules=None, *, candidate_policy=None):
    if candidate_policy is not None or os.environ.get('TAIKO_MAKINA_MODEL') == 'continuous-candidate':
        from .continuous_engine import ContinuousGrowthEngine
        return ContinuousGrowthEngine(db_path, rules, policy=candidate_policy)
    from .weekly_engine import GrowthEngine as WeeklyGrowthEngine
    return WeeklyGrowthEngine(db_path, rules)
