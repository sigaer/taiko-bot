"""One Shanghai calendar for R2. Freeze this anchor permanently on first release.

Before first rollout move only STARTS. Never move it for a later rule or
season: append a dated rule / theme instead. A running process never derives
a new start from its own clock.
"""
from datetime import date, datetime, time

from .reward_weeks import SHANGHAI, WEEK

STARTS = '2027-01-04'
SEASON_WEEKS = 12
SEASON = SEASON_WEEKS * WEEK


def monday(iso_day):
    day = date.fromisoformat(iso_day)
    if day.weekday() or day.isoformat() != iso_day:
        raise ValueError('请指定上海时间的周一（YYYY-MM-DD）')
    return int(datetime.combine(day, time.min, SHANGHAI).timestamp())


ANCHOR = monday(STARTS)


def anniversary(start, years):
    """Observe a 29 February start on 1 March once a full non-leap year has passed."""
    try:
        return start.replace(year=start.year + years)
    except ValueError:
        return date(start.year + years, 3, 1)


def season_start(number):
    if type(number) is not int or number < 1:
        raise ValueError('主题从第 1 季开始')
    return ANCHOR + (number - 1) * SEASON


def preflight(deploy_at):
    """A release-time guard only. Restarts and recoveries keep the original anchor."""
    if deploy_at >= ANCHOR:
        raise ValueError('首次上线前须把 STARTS 整体顺延到未来的周一')
    return STARTS
