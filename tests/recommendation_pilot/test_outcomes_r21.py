import unittest

from taiko_bot.portfolio.outcomes import carry_counter_epochs, metrics, observe, settle

CID = 'song:9:course:4'
SENT = '2026-09-10T03:00:00Z'  # 11:00 Shanghai
AT = '2026-09-10T10:00:00Z'


def snapshot(stage=7, score=800, *, sync='10:00:00', last='09:00:00', source='wahlap', **fields):
    row = dict(song_no=9, level=4, high_score=score, stage_cnt=stage, best_score_rank=4,
               clear_cnt=0, full_combo_cnt=0, dondaful_combo_cnt=0, ok_cnt=13, ng_cnt=1)
    row.update(fields)
    row['update_datetime'] = '2026-09-10 ' + last
    return {'_meta': dict(source=source, source_account='3', synced_at='2026-09-10 ' + sync),
            'songs': [row]}


def action(module='pb', kind='stable_pb', field='high_score', threshold=900):
    return dict(actionId=kind, chart_id=CID, module=module, kind=kind, deliveredAt=SENT,
                target=threshold, lifecycle=dict(field=field, threshold=threshold))


def ledger(old, new, *actions):
    batch = dict(playerId='3', batchId='b', deliveredActions=actions)
    events = [dict(playerId='3', batchId='b', actionId=a['actionId'], module=a['module'],
                   chartId=CID, eventType='RecommendationDelivered', sourceId='p', timestamp=SENT,
                   payload={}) for a in actions]
    return events + settle(batch, observe(old, [CID]), observe(new, [CID]), 'p2', AT)


class OutcomeTelemetry(unittest.TestCase):
    def test_exact_counter_distinct_from_score_updates_and_success(self):
        new = snapshot(10, 925, sync='17:00:00', last='15:00:00', best_score_rank=5)
        events = ledger(snapshot(), new, action(), action('flag', 'gold', 'best_score_rank', 5))
        result = metrics(events + events)
        self.assertEqual((result['completedActions'], result['attemptedActions']), (2, 2))
        self.assertEqual((result['sourceIntervalAttempts'], result['observedScoreUpdates'],
                          result['pbImprovements']), (3, 1, 1))
        self.assertIsNone(result['exactAttemptCount'])
        self.assertEqual(result['attemptsPerAction']['unknownActions'], 2)
        self.assertEqual(result['goalCompletionRate']['value'], 1)
        self.assertEqual(result['flagCompletionRate']['value'], 1)
        self.assertEqual(result['pbImprovementRate']['value'], 1)
        self.assertIsNone(result['perAttemptSuccessRate']['value'])

    def test_single_increment_after_delivery_without_pb(self):
        new = snapshot(8, 800, sync='17:00:00', last='15:00:00')
        result = metrics(ledger(snapshot(), new, action('specialist', 'train_rhythm', '', None)))
        self.assertEqual(result['exactAttemptCount'], 1)
        self.assertEqual(result['attemptsPerAction']['value'], 1)
        self.assertEqual(result['completedActions'], 0)
        self.assertEqual(result['pbImprovements'], 0)

    def test_stale_last_play_cannot_place_a_positive_counter_delta_before_delivery(self):
        new = snapshot(8, 805, sync='17:00:00', last='09:00:00')
        result = metrics(ledger(snapshot(),new,action()))
        self.assertEqual(result['sourceIntervalAttempts'],1)
        self.assertIsNone(result['exactAttemptCount'])
        self.assertEqual(result['attemptUnknownActions'],1)

    def test_prior_activity_and_no_new_observation(self):
        new = snapshot(8, 805, sync='17:00:00', last='10:30:00')
        events = ledger(snapshot(), new, action())
        self.assertEqual(metrics(events)['exactAttemptCount'], 0)
        self.assertEqual(metrics(events)['unattemptedActions'], 1)
        self.assertIn('GoalProgressed', {e['eventType'] for e in events})
        self.assertEqual(metrics(ledger(snapshot(), snapshot(), action()))['attemptUnknownActions'], 1)
        # Later sync with only changed timestamps does not produce score updates.
        new = snapshot(sync='17:00:00', last='15:00:00')
        result = metrics(ledger(snapshot(), new, action()))
        self.assertEqual((result['unattemptedActions'], result['observedScoreUpdates']), (1, 0))

    def test_pb_only_and_manual_are_observable_without_attempts(self):
        new = snapshot(score=905, sync='17:00:00', last='15:00:00')
        old = snapshot()
        for row in (old, new):
            del row['songs'][0]['stage_cnt']
        for source in ('wahlap', 'web-account', 'unknown', 'merged-bind'):
            old['_meta']['source'] = new['_meta']['source'] = source
            events = ledger(old, new, action())
            self.assertNotIn('AttemptRecorded', {e['eventType'] for e in events})
            result = metrics(events)
            self.assertEqual((result['pbImprovements'], result['completedWithUnknownAttempt']), (1, 1))
            self.assertIsNone(result['goalCompletionRate']['value'])
            self.assertEqual(result['attemptUnknownActions'], 1)

    def test_real_flag_and_hierarchical_crowns(self):
        flag = action('flag', 'flag_gold', 'best_score_rank', 5)
        crown = [action('crown', kind, field, 1) for kind, field in (
            ('clear', 'clear_cnt'), ('full_combo', 'full_combo_cnt'), ('dondaful_combo', 'dondaful_combo_cnt'))]
        new = snapshot(8, 995, sync='16:00:00', last='13:00:00', dondaful_combo_cnt=1)
        result = metrics(ledger(snapshot(), new, flag, *crown))
        self.assertEqual(result['flagCompletionRate']['value'], 0)
        self.assertEqual(result['crownUpgradeRate']['value'], 1)
        self.assertEqual(result['goalCompletionRate']['value'], .75)
        self.assertEqual(result['sourceIntervalAttempts'], 1)
        self.assertEqual(result['exactAttemptCount'], 1)
        self.assertEqual(result['attemptsPerAction']['value'], 1)

    def test_ambiguous_first_seen_and_source_changes(self):
        old = snapshot()
        new = snapshot(8, 910, sync='17:00:00', last='15:00:00')
        old['songs'].append(dict(old['songs'][0], high_score=700))
        self.assertEqual(observe(old, [CID])[CID]['state'], 'ambiguous')
        self.assertEqual(metrics(ledger(old, new, action()))['pbImprovements'], 0)
        old['songs'] = []
        first = metrics(ledger(old, new, action('specialist', 'train_speed', '', None)))
        self.assertEqual(first['attemptedActions'], 1)
        self.assertIsNone(first['exactAttemptCount'])
        self.assertEqual(first['pbImprovements'], 0)
        old = snapshot(source='web-account')
        self.assertEqual(metrics(ledger(old, new, action()))['completedActions'], 0)
        self.assertEqual(metrics(ledger(old, new, action()))['attemptUnknownActions'], 1)

    def test_scope_and_counter_regression(self):
        new = snapshot(3, 810, sync='17:00:00', last='15:00:00')
        new['songs'].append(dict(new['songs'][0], song_no=555))
        self.assertEqual(set(observe(new, [CID])), {CID})
        self.assertIsNone(metrics(ledger(snapshot(), new, action()))['sourceIntervalAttempts'])
        old = snapshot()
        new = snapshot(8, 820, sync='17:00:00', last='15:00:00')
        for s in (old, new):
            s['_meta']['source_account'] = 'another'
        self.assertIsNone(metrics(ledger(old, new, action()))['sourceIntervalAttempts'])

    def test_rebound_is_not_new_play_or_improvement(self):
        old = observe(snapshot(stage=10, score=930), [CID])
        reset = carry_counter_epochs(old, observe(snapshot(stage=3, score=800), [CID]))
        after = observe(snapshot(stage=10, score=930, sync='17:00:00', last='15:00:00'), [CID])
        batch = dict(playerId='3', batchId='b', deliveredActions=[action()])
        events = settle(batch, reset, after, 'p3', AT)
        self.assertEqual([e['eventType'] for e in events], ['GoalSuperseded'])
        self.assertIsNone(events[0]['payload']['sourceIntervalAttempts'])

    def test_hiroba_counter_and_capture_timestamps(self):
        old = snapshot(source='hiroba')
        new = snapshot(9, 910, sync='17:00:00', last='15:00:00', source='hiroba')
        result = metrics(ledger(old, new, action()))
        self.assertEqual(result['sourceIntervalAttempts'], 2)
        self.assertIsNone(result['exactAttemptCount'])
        old['songs'][0]['stage_cnt'] = 0
        self.assertIsNone(metrics(ledger(old, new, action()))['sourceIntervalAttempts'])

    def test_open_and_unknown_exposures_reported(self):
        events = ledger(snapshot(), snapshot(8, sync='16:00:00', last='14:00:00'), action())
        events.append(dict(events[0], actionId='open'))
        result = metrics(events)
        self.assertEqual((result['deliveredActions'], result['openActions'], result['attemptUnknownActions']), (2, 1, 1))
        self.assertEqual(result['exposureToAttemptRate']['confirmedLowerBound'], .5)
        self.assertIsNone(result['exposureToAttemptRate']['value'])
