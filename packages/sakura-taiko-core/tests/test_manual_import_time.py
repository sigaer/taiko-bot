from datetime import date
import unittest
from sakura_taiko_core.recommendation.support import entry_age_days

class ManualImportTimeTests(unittest.TestCase):
    def test_marker_is_unknown_recency_without_changing_real_score_dates(self):
        for value in ['2765-01-01','2765-01-01 00:00:00','2765-01-01T00:00:00+08:00','2765/01/01']:
            self.assertIsNone(entry_age_days({'update_datetime':value},today=date(2026,11,24)))
        self.assertEqual(entry_age_days({'update_datetime':'2026-11-22 00:00:00'},today=date(2026,11,24)),2)
