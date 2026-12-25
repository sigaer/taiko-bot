"""What the Shanghai calendar can say. Nothing here describes the player's own day."""
from datetime import datetime

from ..reward_weeks import SHANGHAI

FIXED = {(1, 1): ('元旦', 'new_year'), (5, 1): ('劳动节', 'labour'), (6, 1): ('儿童节', 'children'),
         (10, 1): ('国庆节', 'national'), (12, 25): ('圣诞节', 'christmas'), (12, 31): ('跨年夜', 'year_end')}
_LUNAR = {('除夕', 'eve'): ('2027-02-05', '2028-01-25', '2029-02-12'),
          ('春节', 'spring_festival'): ('2027-02-06', '2028-01-26', '2029-02-13'),
          ('元宵节', 'lantern'): ('2027-02-20', '2028-02-09', '2029-02-27'),
          ('端午节', 'dragon_boat'): ('2027-06-09', '2028-05-28', '2029-06-16'),
          ('七夕', 'qixi'): ('2027-08-08', '2028-08-26', '2029-08-16'),
          ('中秋节', 'mid_autumn'): ('2027-09-15', '2028-10-03', '2029-09-22')}
# Checked against the ICU Chinese calendar. After 2029 only fixed dates remain until someone extends the table.
LUNAR = {day: names for names, days in _LUNAR.items() for day in days}


def festival(now):
    """Facts for the festival scene, empty on an ordinary day."""
    today = datetime.fromtimestamp(now, SHANGHAI)
    name, key = LUNAR.get(today.date().isoformat()) or FIXED.get((today.month, today.day)) or ('', '')
    return {'festival': name, key: True} if name else {}


def time_scene(now):
    """Early afternoon has no greeting of its own, so it returns ''."""
    hour = datetime.fromtimestamp(now, SHANGHAI).hour
    for scene, start, end in (('time_morning', 5, 11), ('time_noon', 11, 14), ('time_evening', 17, 22)):
        if start <= hour < end:
            return scene
    return 'time_night' if hour >= 22 or hour < 5 else ''


def season_scene(now):
    return ('winter', 'spring', 'summer', 'autumn')[datetime.fromtimestamp(now, SHANGHAI).month % 12 // 3]
