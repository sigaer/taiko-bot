"""Completion and progress of the previous sheet, derived without recording anything."""
import unittest

from taiko_bot.portfolio.outcomes import observe
from taiko_bot.portfolio.recap import recap

CID = 'song:9:course:4'
SENT = '2026-09-10T03:00:00Z'
AT = '2026-09-10T10:00:00Z'


def snapshot(stage=7, score=800, *, sync='10:00:00', last='09:00:00', source='wahlap', **fields):
    row = dict(song_no=9, level=4, high_score=score, stage_cnt=stage, best_score_rank=4,
               clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0, ok_cnt=13, ng_cnt=5)
    row.update(fields)
    row['update_datetime'] = '2026-09-10 ' + last
    return {'_meta': dict(source=source, source_account='3', synced_at='2026-09-10 ' + sync), 'songs': [row]}


def action(module='pb', kind='stable_pb', field='high_score', threshold=900):
    lifecycle = dict(field=field, threshold=threshold) if field else {}
    return dict(actionId=kind, chart_id=CID, module=module, kind=kind, deliveredAt=SENT,
                target=threshold, lifecycle=lifecycle)


def review(new, *actions, old=None):
    batch = dict(playerId='3', batchId='b', playerSnapshotId='p', deliveredActions=actions)
    return recap(batch, observe(old or snapshot(), [CID]), new, 'p2', AT)


class RecapTests(unittest.TestCase):
    def test_unchanged_scores_leave_every_goal_open(self):
        rows = review(snapshot(), action(), action('crown', 'full_combo', 'full_combo_cnt', 1),
                      action('specialist', 'train_speed', None, None))
        self.assertEqual(rows, [])

    def test_met_goals_and_partial_advances_are_separate_states(self):
        pb, flag = action(), action('flag', 'flag_jinya', 'best_score_rank', 5)
        crown = action('crown', 'full_combo', 'full_combo_cnt', 1)
        new = snapshot(10, 870, sync='17:00:00', last='15:00:00', ng_cnt=2)
        rows = {row['action']['actionId']: row for row in review(new, pb, flag, crown)}
        self.assertEqual({key: row['state'] for key, row in rows.items()},
                         dict(stable_pb='progressed', flag_jinya='progressed', full_combo='progressed'))
        self.assertEqual(rows['stable_pb']['progress'], dict(measure='high_score', before=800, after=870))
        self.assertEqual(rows['full_combo']['progress'], dict(measure='ng_cnt', before=5, after=2))
        self.assertIs(rows['stable_pb']['action'], pb)

        new = snapshot(10, 925, sync='17:00:00', last='15:00:00', best_score_rank=5, full_combo_cnt=1, ng_cnt=0)
        rows = review(new, pb, flag, crown)
        self.assertEqual([(row['action']['actionId'], row['state'], row['progress']) for row in rows],
                         [('stable_pb', 'achieved', None), ('flag_jinya', 'achieved', None),
                          ('full_combo', 'achieved', None)])

    def test_one_recorded_play_completes_a_specialist_card(self):
        train = action('specialist', 'train_speed', None, None)
        played = snapshot(8, sync='17:00:00', last='15:00:00')
        self.assertEqual([row['state'] for row in review(played, train)], ['achieved'])
        self.assertEqual(review(snapshot(sync='17:00:00'), train), [])
        # A play alone neither completes nor advances a score goal.
        self.assertEqual(review(played, action()), [])

    def test_a_play_known_to_precede_delivery_does_not_complete_a_specialist_card(self):
        train = action('specialist', 'train_speed', None, None)
        # Scores synced at 10:00, one play at 10:30, the sheet delivered at 11:00,
        # scores synced again at 13:00: the card was not on screen for that play.
        early = snapshot(8, sync='13:00:00', last='10:30:00')
        self.assertEqual(review(early, train), [])
        # Two plays, the last one after delivery: the card was acted on.
        both = snapshot(9, sync='17:00:00', last='15:00:00')
        self.assertEqual([row['state'] for row in review(both, train)], ['achieved'])
        # Hiroba reports when it was read, not when a chart was played, so the
        # play cannot be placed on either side of delivery and still counts.
        undated = snapshot(8, sync='17:00:00', last='17:00:00', source='hiroba')
        self.assertEqual([row['state'] for row in review(undated, train, old=snapshot(source='hiroba'))], ['achieved'])

    def test_goal_already_met_before_the_sheet_is_not_claimed(self):
        old = snapshot(score=950)
        self.assertEqual(review(snapshot(9, 960, sync='17:00:00', last='15:00:00'), action(), old=old), [])


if __name__ == '__main__':
    unittest.main()
