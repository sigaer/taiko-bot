from dataclasses import replace
import unittest

from test_acceptance_r191 import inputs, run_case
from test_pb_r173 import NOW
from test_portfolio_flag import fixture as flag_fixture
from taiko_bot.portfolio import peer_difficulty


def row(song, score, middle, *, players=40, ess=30, family=None):
    return dict(canonicalChartId=f'song:{song}:course:5', song_id=song, level=5, currentPB=score,
                familyId=family or f'song:{song}',
                cohort=dict(playerCount=players, effectiveSampleSize=ess, q25=middle - 40_000, q50=middle,
                            q75=middle + 40_000, grade='Usable'))


def played(target, *, others=10, habit=10_000):
    rows = [row(i, 900_000 + habit, 900_000) for i in range(2, 2 + others)] + [target]
    return rows, {(r['song_id'], 5): 10. for r in rows}


class LimitTest(unittest.TestCase):
    def test_hard_chart_uses_its_peers_and_this_players_habit(self):
        rows, constants = played(row(1, 600_000, 750_000))
        limit = peer_difficulty.limits(rows, constants)
        self.assertEqual({'song:1:course:5'}, set(limit))
        limit = limit['song:1:course:5']
        self.assertEqual((-150_000, 760_000, 790_000, 820_000),
                         (limit['gap'], limit['usual'], limit['stable'], limit['pb_challenge']))

    def test_ordinary_and_easy_charts_are_untouched(self):
        for middle in (871_000, 900_000, 980_000):
            self.assertEqual({}, peer_difficulty.limits(*played(row(1, 600_000, middle))))

    def test_needs_enough_players_and_similar_charts(self):
        for target in (row(1, 600_000, 750_000, players=7), row(1, 600_000, 750_000, ess=4.9)):
            self.assertEqual({}, peer_difficulty.limits(*played(target)))
        self.assertEqual({}, peer_difficulty.limits(*played(row(1, 600_000, 750_000), others=7)))
        rows, constants = played(row(1, 600_000, 750_000))
        self.assertEqual({}, peer_difficulty.limits(rows, constants | {(1, 5): 11.}))
        self.assertEqual({}, peer_difficulty.limits(rows, {}))
        self.assertEqual({}, peer_difficulty.limits([dict(r, cohort={}) for r in rows], constants))

    def test_other_charts_of_the_same_song_do_not_vouch(self):
        rows, constants = played(row(1, 600_000, 750_000), others=7)
        rows.append(dict(row(99, 910_000, 900_000), familyId='song:1'))
        self.assertEqual({}, peer_difficulty.limits(rows, constants | {(99, 5): 10.}))

    def test_player_above_the_peers_keeps_a_small_step(self):
        limit = peer_difficulty.limits(*played(row(1, 880_050, 750_000)))['song:1:course:5']
        self.assertEqual((890_000, 890_000), (limit['stable'], limit['pb_challenge']))


class ApplyTest(unittest.TestCase):
    def decision(self):
        r, p, q, fit, structure, errors = inputs()
        return r, p, run_case(r, p, q, fit, structure, errors)[1]

    def test_lowers_the_goal_and_keeps_it_checked(self):
        r, p, decision = self.decision()
        before = decision['targets']['stable']['executableTarget']
        target = (r['currentPB'] + before) // 200 * 100
        result = peer_difficulty.apply(r, decision, p, dict(stable=target, pb_challenge=target + 100), NOW)
        slot = result['targets']['stable']
        self.assertEqual((target, before), (slot['executableTarget'], slot['beforePeerDifficulty']))
        self.assertEqual(target, slot['action']['targetScore'])
        self.assertEqual(target, slot['action']['action']['target_score'])
        self.assertEqual('ready_now', slot['b4']['readiness'])

    def test_never_raises_a_goal_and_ignores_other_charts(self):
        r, p, decision = self.decision()
        before = {k: t['executableTarget'] for k, t in decision['targets'].items()}
        peer_difficulty.apply(r, decision, p, None, NOW)
        self.assertNotIn('peerDifficulty', decision)
        peer_difficulty.apply(r, decision, p, dict(stable=1_100_000, pb_challenge=1_100_000), NOW)
        self.assertEqual(before, {k: t['executableTarget'] for k, t in decision['targets'].items()})
        self.assertNotIn('beforePeerDifficulty', decision['targets']['stable'])

    def test_badge_line_must_sit_inside_the_limit(self):
        chart, = flag_fixture().charts
        self.assertTrue(peer_difficulty.reachable(chart, 950_000))
        limited = replace(chart, evidence=dict(chart.evidence, decision=dict(peerDifficulty=dict(stable=940_000))))
        self.assertTrue(peer_difficulty.reachable(limited, 940_000))
        self.assertFalse(peer_difficulty.reachable(limited, 950_000))


if __name__ == '__main__':
    unittest.main()
