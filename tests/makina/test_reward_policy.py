"""Approved configuration and the actual purchasable catalog are authoritative."""
import json
import unittest
from unittest.mock import patch

from taiko_bot.makina.reward_policy import RewardPolicy
from scripts.makina import simulate_continuous_economy as simulation


class ApprovedPolicyTests(unittest.TestCase):
    def test_approved_mapping_and_unchanged_caps(self):
        policy = RewardPolicy()
        self.assertEqual(policy.approval, 'Owner Approved')
        self.assertEqual([policy.growth(n) for n in range(14)],
                         [0, 8, 16, 25, 33, 41, 50, 58, 66, 75, 83, 91, 100, 100])
        self.assertEqual((policy.opportunities, policy.exp_cap, policy.sand_cap), (12, 100, 80))

    def test_historical_candidate_snapshot_keeps_its_numbers(self):
        old = dict(version='makina.continuous-candidate/1', opportunities=10, growth_cap=100,
                   exp_cap=100, sand_cap=80, review_status='candidate')
        frozen = RewardPolicy.from_snapshot(old)
        self.assertEqual((frozen.opportunities, frozen.growth(9), frozen.version), (10, 90, old['version']))
        self.assertEqual(old['review_status'], 'candidate')

    def test_report_ignores_defunct_rules_shop_and_recomputes_buying_power(self):
        rules = simulation.load_rules()
        rules['shop'] = [dict(id='defunct-dialogue', name='废弃商品', price=1)]
        with patch.object(simulation, 'load_rules', return_value=rules):
            data, markdown = simulation.reports()
        report = json.loads(data)
        self.assertEqual((report['shop_count'], report['shop_total']), (11, 3010))
        self.assertEqual(report['whole_catalog_weeks'], dict(at_6=151, at_12=38))
        self.assertNotIn('废弃商品', markdown)
        self.assertNotIn('defunct-dialogue', data)
