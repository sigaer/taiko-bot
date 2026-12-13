"""Same-pool checks on the actually visible prefix, including R3 reserves."""
from copy import deepcopy
from random import Random
import unittest

from taiko_bot.portfolio import batch_selection, display_capacity, policy, practice_preferences as prefs
from taiko_bot.portfolio.practice_intensity import measure
from taiko_bot.portfolio.presentation import project_bot
from test_recommendation_preferences import pool, state


def candidates():
    """Known increasing demands within each module, without using the selector's grade."""
    rows = pool()
    for a in rows:
        n = int(a['actionId'].split('-')[1]) + 1
        a['demand'] = n
        d = a['evidence']['details'] = {}
        if a['module'] == 'pb':
            a['target'] = a['currentScore'] + n * 250
            d.update(scoreCeiling=1000000, localUpper=a['target'])
        elif a['module'] == 'flag':
            d.update(flagChallengeFit=dict(band='Growth', gapFractionOfCeiling=n / 1000))
        elif a['module'] == 'specialist':
            a['kind'] = 'train_complex'
            d.update(fit=dict(stage='进阶', load=.94 + n / 1000))
        else:
            d.update(core=dict(primary=n, secondary=2*n))
    return rows


def visible(rows, focus='均衡', *, selector=batch_selection.select_display, **kwargs):
    outputs = []
    for intensity in ('轻松', '均衡', '挑战'):
        preference = dict(focus=focus, intensity=intensity)
        args = dict(state(preference, policyVersion=policy.R3), **kwargs)
        selected = selector(rows, args)
        limits = prefs.limits(preference, 4)
        sheet = project_bot(dict(displayActions=selected, displayLimits=limits))
        by_id = {a['actionId']: a for a in selected}
        outputs.append([by_id[key] for key in sheet.action_ids])
    return outputs


class PracticeIntensityTests(unittest.TestCase):
    def test_each_focus_scales_every_module_even_when_pool_is_already_sorted(self):
        rows = candidates()
        original = deepcopy(rows)
        for focus in prefs.CONFIG['focus']:
            for source in (rows, rows[::-1]):
                sheets = visible(source, focus, displayPolicy=dict(version=display_capacity.VERSION, limit=6))
                for module in ('pb', 'flag', 'specialist', 'crown'):
                    with self.subTest(focus=focus, module=module, ascending=source is rows):
                        totals = [sum(a['demand'] for a in shown if a['module'] == module) for shown in sheets]
                        self.assertLess(totals[0], totals[1])
                        self.assertLess(totals[1], totals[2])
        self.assertEqual(rows, original)

    def test_stable_margin_and_local_gain_do_not_mix(self):
        rows = candidates()[:12]
        for i, a in enumerate(rows[:8]):
            a['target'] = 900000
            a['evidence']['b4'] = dict(actionability=dict(readiness='ready_now'))
            a['evidence']['details']['models'] = dict(V1=dict(stable=920000-i*500))
        for shown in visible(rows):
            self.assertTrue(all(prefs.stage(a) == 0 for a in shown))
        totals = [sum(a['demand'] for a in shown) for shown in visible(rows)]
        self.assertLess(totals[0], totals[1])
        self.assertLess(totals[1], totals[2])
        self.assertIsNone(prefs.stage(rows[-1]))

    def test_crown_rubrics_are_separate_and_inconsistent_gaps_are_incomparable(self):
        fc, other, df, clear = candidates()[-4:]
        other['evidence']['details']['core']['secondary'] = 1
        df['kind'] = 'dondaful_combo'
        df['evidence']['details']['dfAttempt'] = dict(ok=2, notes=600)
        clear['kind'] = 'clear'
        clear['evidence']['details']['core']['primary'] = .03
        for a in (other, df, clear):
            self.assertFalse(measure(a).harder_than(measure(fc)))
            self.assertFalse(measure(fc).harder_than(measure(a)))
        harder = deepcopy(df)
        harder['evidence']['details']['dfAttempt']['ok'] = 3
        self.assertTrue(measure(harder).harder_than(measure(df)))

    def test_unknown_actions_and_empty_or_exhausted_pools_fall_back_in_place(self):
        rows = candidates()[:20]
        for a in rows[:4]:
            a['evidence']['details'] = {}
            self.assertIsNone(prefs.stage(a))
            self.assertIsNone(measure(a))
        for source in ([], rows, rows[-3:]):
            self.assertEqual(visible(source), [source[:4]] * 3)
        rows[-1]['evidence']['details']['scoreCeiling'] = float('nan')
        self.assertIsNone(measure(rows[-1]))

    def test_badge_grade_cannot_override_a_contradictory_score_gap(self):
        rows = candidates()[60:70]
        for a in rows:
            a['evidence']['details']['flagChallengeFit'] = dict(band='Growth', gapFractionOfCeiling=.03)
        for a in rows[4:]:
            a['evidence']['details']['flagChallengeFit'] = dict(band='Comfort', gapFractionOfCeiling=.05)
        self.assertEqual(visible(rows), [rows[:4]] * 3)

    def test_exploration_is_not_interchanged_with_training(self):
        rows = candidates()[120:140]
        for a in rows[:4]:
            a['kind'] = 'explore_chart'
        self.assertEqual(visible(rows, '探索'), [rows[:4] + rows[4:6], rows[:4] + [rows[6], rows[5]],
                                              rows[:4] + rows[6:8]])

    def test_replay_shared_families_rotations_partial_history_and_invalidations(self):
        rng = Random(485)
        for case in range(40):
            rows = candidates()
            for a in rows:
                a['family'] = 'f' + str(rng.randrange(55))
            rng.shuffle(rows)
            prior = rows[:12]
            last = {a['family']: rng.randrange(3) for a in rows[12:46]}
            last.update({a['family']: 3 for a in prior})
            args = dict(lastShown=last, displayIds=[a['actionId'] for a in prior],
                        displayPolicy=dict(version=display_capacity.VERSION, limit=6))
            focus = list(prefs.CONFIG['focus'])[case % 5]
            for a in rows[::17]:
                a['evidence']['b4'] = dict(actionability=dict(readiness='blocked'))
            for a in rows[::13]:
                a['evidence']['details'] = {}
            args['invalidated'] = [a['actionId'] for a in rows[::11]]
            sheets = visible(rows, focus, **args)
            for sheet in sheets:
                self.assertEqual(len(sheet), 16)
                self.assertEqual(len({a['family'] for a in sheet}), 16)
                self.assertFalse(any(a['actionId'] in args['invalidated'] for a in sheet))
                self.assertFalse(any(batch_selection.readiness(a) == 'blocked' for a in sheet))
            for triple in zip(*sheets, strict=True):
                self.assertEqual(len({a['module'] for a in triple}), 1)
                self.assertEqual(len({last.get(a['family']) for a in triple}), 1)
                if any(measure(a) is None for a in triple):
                    self.assertEqual(len({a['actionId'] for a in triple}), 1)
                demands = [a['demand'] for a in triple]
                self.assertEqual(demands, sorted(demands))
