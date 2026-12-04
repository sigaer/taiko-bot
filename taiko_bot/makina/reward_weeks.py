"""Reward ownership uses Shanghai natural weeks, independently of goal lifetime."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

SHANGHAI = ZoneInfo('Asia/Shanghai')
WEEK = 7 * 86400


def week_start(stamp):
    today = datetime.fromtimestamp(stamp, SHANGHAI)
    monday = today.date() - timedelta(days=today.weekday())
    return int(datetime.combine(monday, datetime.min.time(), SHANGHAI).timestamp())


def interval_week(start, end):
    """No exact time is invented for an interval straddling Monday."""
    if start is None or end is None or start > end:
        return None
    return week_start(start) if week_start(start) == week_start(end) else None
