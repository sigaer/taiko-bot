"""Tier progress after a corrected play. Paid slots and earlier awards never change."""
from dataclasses import dataclass
import json

from . import practice_revision
from .release_calendar import ANCHOR
from .reward_policy import RewardPolicy


@dataclass(frozen=True, slots=True)
class Week:
    policy: RewardPolicy
    used: int
    verified: int
    growth: int
    revised: bool

    @property
    def credited_growth(self):
        # The nominal value of all spent slots (including preserved legacy
        # growth) can be higher than the evidence for a new tier.
        return max(self.growth, self.policy.growth(self.used))


def slots(conn, player, week):
    """At most the paid slots, each with one indexed probe for a withdrawal."""
    # Both schemas require positive slot numbers. The explicit range
    # lets SQLite skip the unbounded, NULL-slot overflow in this week.
    paid = conn.execute("""
        SELECT o.chart,o.event_id,(SELECT amended.id FROM practice_event amended
            WHERE amended.player=o.player AND amended.chart=o.chart AND amended.id>o.event_id
              AND amended.event_key=(SELECT 'revision/' || o.event_id) LIMIT 1)
        FROM weekly_reward_opportunity o
        WHERE o.player=? AND o.week=? AND o.slot>0""", (player, week)).fetchall()
    return paid, week >= ANCHOR and any(revision is not None for _, _, revision in paid)


def read(conn, player, week, budget=None):
    if budget is None:
        budget = conn.execute('SELECT * FROM weekly_reward_budget WHERE player=? AND week=?',
                              (player, week)).fetchone()
    policy = RewardPolicy.from_snapshot(json.loads(budget['policy']))
    paid, revised = slots(conn, player, week)
    used = count = len(paid)
    if revised:
        # The old slot survives. Its chart can prove a new play later in
        # this same week, and another verified chart can arrive after all
        # slots are spent. Neither can mint a second slot or repay a tier.
        charts = {chart for chart, event, _ in paid if event is None}
        index = '' if getattr(conn, 'postgres', False) else ' INDEXED BY practice_event_week'
        query = ("SELECT DISTINCT chart FROM practice_event e" + index +
                 " WHERE player=? AND reward_week=? AND kind='play' AND " + practice_revision.current() +
                 " LIMIT ?")
        charts.update(chart for chart, in conn.execute(query, (player, week, used)))
        count = min(used, len(charts))
    return Week(policy, used, count, max(budget['legacy_growth'], policy.growth(count)), revised)
