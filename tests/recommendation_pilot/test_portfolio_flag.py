from dataclasses import replace
import unittest

from taiko_bot.portfolio.contracts import ChartContext, PlayerSnapshot, plain
from taiko_bot.portfolio.flag import generate, next_flag
from taiko_bot.recommendation_pilot.actionability import compose_priority
from test_actionability_r11 import score_fixture


def fixture():
    _, ev, now = score_fixture()
    chart_id = 'song:1:course:4'
    ev['scope']['canonicalChartId'] = ev['prediction']['canonicalChartId'] = chart_id
    chart = ChartContext(chart_id, 'song:1', 'Synthetic', 4, 8, 900000,
        dict(song_no=1, level=4, best_score_rank=6, high_score=900000),
        dict(decision=dict(confidence='High'), prediction=dict(V1=dict(status='available',
             referenceRollSpeedIPS=20, evidence=ev))))
    row = dict(publication='pub', fingerprint='player-1', catalog='cat', rank=7, key='ziya',
               score=900000, threshold=950000, source='source-1', evaluator_index=70, band_index=60)
    return PlayerSnapshot('pub', 'player-1', 'cat', now.isoformat(), (chart,), dict(flag_rows={chart_id: row}))


class FlagTest(unittest.TestCase):
    def test_immediate_and_completed_transitions(self):
        for current, target in [(4, (5, 'jinya')), (5, (6, 'fenya')), ('6', (7, 'ziya')),
                                (7, (8, 'goku')), (8, None), (2, None), (0, None),
                                (None, None), (True, None), (3.5, None)]:
            with self.subTest(rank=current):
                self.assertEqual(target, next_flag(dict(best_score_rank=current, high_score=999999)))
        self.assertIsNone(next_flag(dict(high_score=999999)))

    def test_rank_gate_uses_concrete_next_requirement(self):
        snap = fixture()
        action, = generate(snap).candidates
        self.assertEqual(('flag_ziya', 950000, 'best_score_rank', 7),
            (action.kind, action.target, action.lifecycle.field, action.lifecycle.threshold))
        self.assertEqual('rank_upgrade', action.evidence.b4['action']['subtype'])
        self.assertEqual(1, len(compose_priority([plain(action.evidence.b4)])))

    def test_state_changes_drop_completed_or_obsolete_goal(self):
        snap = fixture()
        chart, = snap.charts
        for rank in (5, 7, 8, None):
            changed = replace(chart, record=dict(chart.record, best_score_rank=rank))
            self.assertFalse(generate(replace(snap, charts=(changed,))).candidates)

    def test_binding_and_stale_b4(self):
        snap = fixture()
        for kwargs in [dict(fingerprint='other'), dict(publication='other'), dict(catalog_revision='v2'),
                       dict(as_of='2026-12-31T12:00:00+08:00')]:
            self.assertFalse(generate(replace(snap, **kwargs)).candidates)
        rows = plain(snap.context)
        row = rows['flag_rows'][snap.charts[0].chart_id]
        for key, value in [('source', 'other'), ('threshold', 900000), ('threshold', 1100000),
                           ('score', 899999), ('rank', 8), ('key', 'goku')]:
            modified = dict(row, **{key: value})
            self.assertFalse(generate(replace(snap, context=dict(flag_rows={snap.charts[0].chart_id: modified}))).candidates)

    def test_population_scores_cannot_supply_personal_readiness(self):
        snap = fixture()
        chart, = snap.charts
        changed = replace(chart, evidence={}, cohort=replace(chart.cohort,
                                local_score={'Q75': 999999}, agent_score={'Q75': 999999}))
        self.assertFalse(generate(replace(snap, charts=(changed,))).candidates)
        self.assertFalse(generate(replace(snap, charts=(replace(chart, current_pb=None, record={}),))).candidates)
