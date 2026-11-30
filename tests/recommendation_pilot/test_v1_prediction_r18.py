import unittest
from sakura_taiko_core.recommendation import estimator as core
from scripts.recommendation_pilot.predict_v1_r18 import offline_roll_policy


class V1PolicyTests(unittest.TestCase):
    def test_fixed_twenty_for_low_and_high_history_and_restore(self):
        original=core._roll_speed_from_chart_evidence
        chart=dict(max_combo=1000,initial_points=1000,roll_total_seconds=2,balloon_hits=10)
        with offline_roll_policy():
            self.assertEqual(core.ROLL_SPEED_CAP,20)
            self.assertEqual(core._score_ceiling_35ips(chart),1005000)
            self.assertEqual(core._roll_speed_from_chart_evidence([],[],4,.25),20)
            self.assertEqual(core._roll_speed_from_chart_evidence([],[],5,.75),20)
            self.assertEqual(core._infer_observed_roll_speed_ips(chart,1000),20)
        self.assertEqual(core.ROLL_SPEED_CAP,35)
        self.assertIs(core._roll_speed_from_chart_evidence,original)
        with self.assertRaises(RuntimeError):
            with offline_roll_policy():raise RuntimeError('fixture')
        self.assertEqual(core.ROLL_SPEED_CAP,35)
        self.assertIs(core._roll_speed_from_chart_evidence,original)
