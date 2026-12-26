"""Recovery accepts independent native evidence only for a genuinely new play."""
from copy import deepcopy
from itertools import product
import unittest

from experience import iso
from test_evidence import CHART, grant
from taiko_bot.makina import continuous_evidence, evidence
from taiko_bot.makina.release_calendar import ANCHOR


def sample(seq, at, **changes):
    row = grant(seq, update_datetime=iso(at - 5), **changes)
    row.current['_meta']['synced_at'] = iso(at)
    return evidence.capture_many(row, [CHART])[CHART]


def recovering(at):
    high = sample(1, at - 120, stage_cnt=9, high_score=960000, best_score_rank=7)
    lower = sample(2, at - 60, stage_cnt=10, high_score=910000, best_score_rank=5)
    return evidence.advance(high, lower)


class Reconfirmed(unittest.TestCase):
    def test_only_one_independently_dated_play_beating_both_old_highs(self):
        at = ANCHOR + 900
        previous = recovering(at)
        original = deepcopy(previous)
        accepted = []
        for count, score, rank, clock in product((10, 11, 12), (950000, 960000, 970000),
                                                 (5, 7, 8), (None, 'invalid', -60, -6, -5, 10)):
            stamp = iso(at + clock) if type(clock) is int else clock
            row = sample(3, at, high_score=score, best_score_rank=rank,
                         stage_cnt=count, highscore_datetime=stamp)
            if continuous_evidence.attendance(previous, row, ANCHOR, at):
                accepted.append((count, score, rank, clock))
        self.assertEqual(accepted, [(11, 970000, 8, -5)])
        self.assertEqual(original, previous)
        self.assertEqual(previous['record']['high_score'], 910000)
        self.assertEqual(evidence.score_floor(previous), 960000)

    def test_clocks_do_not_waive_account_lineage_or_a_counter_reset(self):
        at = ANCHOR + 900
        previous = recovering(at)
        current = sample(3, at, high_score=1000000, best_score_rank=8, stage_cnt=11,
                         full_combo_cnt=1, dondaful_combo_cnt=1, highscore_datetime=iso(at - 5))
        self.assertTrue(evidence.reconfirmed_score(previous, current))
        for field, value in (('stage_cnt', 11), ('clear_cnt', 2), ('full_combo_cnt', 1),
                             ('dondaful_combo_cnt', 1)):
            lower = dict(previous, counterFloor={**previous['counterFloor'], field: value})
            self.assertFalse(evidence.reconfirmed_score(lower, current), field)
        for change in (dict(parent='other'), dict(sequence=4), dict(binding='another'),
                       dict(fingerprint=previous['fingerprint']), dict(rawChart='different'),
                       dict(player='someone'), dict(scoreConflict=True), dict(state='ambiguous'),
                       dict(record=dict(current['record'], full_combo_cnt=2))):
            self.assertFalse(evidence.reconfirmed_score(previous, dict(current, **change)), change)

    def test_late_observation_does_not_extend_the_new_rule_back_to_a_closed_week(self):
        at = ANCHOR + 1
        previous = recovering(at)
        current = sample(3, at, high_score=1000000, best_score_rank=8, stage_cnt=11,
                         highscore_datetime=iso(at - 5))
        self.assertIsNone(continuous_evidence.attendance(previous, current, ANCHOR - 300, at))
