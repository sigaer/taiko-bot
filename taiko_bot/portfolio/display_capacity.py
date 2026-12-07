"""Four cards per module; retain catalog-bound capacity metadata for auditing."""
from collections import Counter
from .contracts import QUOTAS

VERSION = 'display-r3.2'
BASE_LIMIT = 4


def candidate_depth(pool):
    families = {module: set() for module in QUOTAS}
    for action in pool:
        families[action['module']].add(action['family'])
    return {module: len(values) for module, values in families.items()}


def freeze(charts, source, pool):
    # prepare() has already resolved source conflicts, chart identity and the CN catalog.
    valid = {}
    if source in ('wahlap', 'hiroba', 'manual'):
        valid = {c.chart_id: c for c in charts if c.current_pb or c.record.get('stage_cnt', 0) > 0}
    families = {c.family for c in valid.values()}
    courses = Counter(c.course for c in valid.values())
    return dict(version=VERSION, validCharts=len(valid), independentFamilies=len(families),
                courses={str(course): courses[course] for course in sorted(courses)},
                limit=BASE_LIMIT, candidateFamilies=candidate_depth(pool))
