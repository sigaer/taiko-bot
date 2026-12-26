"""A delayed initial deployment moves every candidate boundary together."""
import unittest

from taiko_bot.makina import bond_catalog, chapters, goal_rewards, release_calendar, wardrobe_catalog
from taiko_bot.makina.reward_weeks import WEEK, week_start


class ReleaseCalendar(unittest.TestCase):
    def test_one_monday(self):
        origin = release_calendar.ANCHOR
        self.assertEqual(origin, week_start(origin))
        self.assertIsNone(bond_catalog.table(origin - WEEK))
        self.assertEqual(bond_catalog.table(origin)['starts'], release_calendar.STARTS)
        self.assertEqual(5, len(wardrobe_catalog.THEMES))
        for i, season in enumerate(wardrobe_catalog.THEMES, 1):
            self.assertEqual((season.start, season.end), chapters.season_bounds(i))
            self.assertEqual(origin + 12 * WEEK * (i - 1), season.start)
            self.assertEqual(chapters.season_at(season.start - 1), i - 1)
            self.assertEqual(chapters.season_at(season.start), i)
        # Earlier releases have their own immutable starts.
        self.assertEqual(goal_rewards.TABLES[0][0], release_calendar.monday('2026-12-21'))

    def test_preflight_only(self):
        origin = release_calendar.ANCHOR
        self.assertEqual(release_calendar.STARTS, release_calendar.preflight(origin - 1))
        with self.assertRaises(ValueError):
            release_calendar.preflight(origin)
        with self.assertRaises(ValueError):
            release_calendar.monday('2027-01-05')
        with self.assertRaises(ValueError):
            release_calendar.monday('2027-01-04T00:01')
        self.assertEqual(1, chapters.season_at(origin))
