from types import SimpleNamespace
import unittest

from taiko_bot.portfolio.outcomes import CUMULATIVE
from taiko_bot.makina.candidates import invalid_reason, list_candidates
from taiko_bot.makina.evidence import advance, capture, accept_reason, source_time, crown_stage
from taiko_bot.makina.continuous_evidence import attendance, achievement

CHART = 'song:9:course:4'
ACCEPTED = '2026-12-01T10:00:00+08:00'
START = '2026-11-30T00:00:00+08:00'
END = '2026-12-07T00:00:00+08:00'
NOW = '2026-12-09T14:00:00+08:00'


def grant(sequence=1, source='wahlap', *, rows=None, hour=9, **fields):
    when = f'2026-12-01 {hour:02}:00:00'
    row = dict(song_no=9, level=4, high_score=900000, best_score_rank=4,
               clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0,
               stage_cnt=8, update_datetime=when)
    proofs = {}
    if source == 'hiroba':
        proofs[CHART] = dict(started_at=f'2026-12-01 {hour-1:02}:59:50',
                                           required_counters=list(CUMULATIVE))
    row.update(fields)
    rows = [row] if rows is None else rows
    current = {'songs': rows, '_meta': dict(source=source, source_account='7', synced_at=when, full=True)}
    result = SimpleNamespace(
        current=current, player_id='7', binding_observation='b1', source=source,
        publication_id=f'p{sequence}', previous_publication_id=f'p{sequence-1}', fingerprint=f'f{sequence}',
        sequence=sequence, catalog_revision='c', lineage=(source, '7', ()),
        chart_proofs=proofs, raw_chart_ids={CHART: CHART}, ambiguous_charts=set(), eligible={CHART}, titles={CHART: '合成曲'}, actions=lambda: (), action_status=lambda a: 'available')
    from taiko_bot.portfolio.crown import next_crown, FIELDS
    crown = next_crown(row) or 'full_combo'
    result.actions = lambda: (
        displayed(result, 'pb', 'stable_pb', 'high_score', 900001),
        displayed(result, 'crown', crown, FIELDS[crown], 1))
    return result


def displayed(g, module, kind, field, threshold, **overrides):
    card = dict(module=module, kind=kind, chartId=CHART, family='f9', title='合成曲',
                publicationId=g.publication_id, sequence=g.sequence, catalogRevision='c', fingerprint=g.fingerprint,
                actionId='a' + module, batchId='b', lifecycle=dict(field=field, threshold=threshold),
                target=threshold, goal='演奏目标', challenge=None, readiness='ready_now', trainingStage=None)
    card.update(overrides)
    return card


def spec(g, category, kind=None):
    return next(s for s in list_candidates(g) if s['category'] == category and (not kind or s['kind'] == kind))


def check(s, a, p, n):
    start, now = (int(source_time(v).timestamp()) for v in (ACCEPTED, NOW))
    play = attendance(p, n, start, now)
    proof = achievement(s, a, p, n, start, play)
    return dict(proof or {}, achieved=proof is not None, grade=proof['grade'] if proof else 'Unknown',
                occurred_at=proof['occurred_at'] if proof else None, observed_crown=crown_stage(n) if proof else None)


class MakinaEvidence(unittest.TestCase):
    def test_only_recommended_charts_and_frozen_goals_are_issued(self):
        current = grant()
        current.current['songs'].append(dict(current.current['songs'][0], song_no=10))
        current.eligible.add('song:10:course:4')
        candidates = list_candidates(current)
        self.assertEqual({row['chart'] for row in candidates}, {CHART})
        self.assertTrue(all(row['action'] for row in candidates))
        growth = next(row for row in candidates if row['category'] == 'score_growth')
        self.assertEqual(growth['predicate']['lifecycle']['threshold'], 900001)
        current.actions = lambda: ()
        self.assertEqual(list_candidates(current), [])

    def test_explicit_unplayed_first_and_missing_scope(self):
        old = grant(stage_cnt=0, high_score=0, best_score_rank=0, clear_cnt=0)
        s = spec(old, 'discovery')
        a = capture(s, old)
        new = capture(s, grant(2, hour=11, stage_cnt=1))
        self.assertTrue(check(s, a, a, new)['achieved'])
        two = capture(s, grant(2, hour=11, stage_cnt=2))
        self.assertFalse(check(s, a, a, two)['achieved'])
        self.assertEqual(list_candidates(grant(rows=[])), [])
        self.assertEqual(list_candidates(grant(source='hiroba', stage_cnt=0, high_score=0,
                                               best_score_rank=0, clear_cnt=0)), [])

    def test_positive_play_time_and_counter_migration(self):
        old = grant()
        for category in ('replay', 'score_growth', 'crown'):
            with self.subTest(category=category):
                s = spec(old, category)
                a = capture(s, old)
                for pub in (grant(2, hour=11), grant(2, hour=11, update_datetime=ACCEPTED),
                            grant(2, hour=11, stage_cnt=7), grant(3, hour=11, stage_cnt=9),
                            grant(2, source='hiroba', hour=11, stage_cnt=9),
                            grant(2, hour=11, stage_cnt=9, clear_cnt=0)):
                    self.assertFalse(check(s, a, a, capture(s, pub))['achieved'])
                child = grant(2, hour=11, stage_cnt=9, high_score=900100, full_combo_cnt=1)
                result = check(s, a, a, capture(s, child))
                self.assertEqual((result['grade'], result['achieved']), ('A', True))

    def test_multi_play_crossing_acceptance_does_not_date_pb(self):
        old = grant()
        child = grant(2, hour=12, stage_cnt=10, high_score=900001)
        for category, expected in [('score_growth', False), ('replay', True)]:
            s = spec(old, category)
            a = capture(s, old)
            self.assertEqual(check(s, a, a, capture(s, child))['achieved'], expected)

    def test_late_wahlap_uses_play_time(self):
        old = grant()
        s = spec(old, 'replay')
        a = capture(s, old)
        new = grant(2, stage_cnt=9, update_datetime='2026-12-06T23:59:59+08:00')
        new.current['_meta']['synced_at'] = '2026-12-09T10:00:00+08:00'
        self.assertTrue(check(s, a, a, capture(s, new))['achieved'])
        new.current['songs'][0]['update_datetime'] = END
        self.assertTrue(check(s, a, a, capture(s, new))['achieved'])

    def test_hiroba_requires_fresh_chart_baseline_and_bounded_interval(self):
        old = grant(source='hiroba')
        s = spec(old, 'replay')
        a = capture(s, old)
        first = capture(s, grant(2, 'hiroba', hour=11, stage_cnt=9))
        second = capture(s, grant(3, 'hiroba', hour=12, stage_cnt=10))
        self.assertFalse(check(s, a, a, first)['achieved'])
        post = advance(a, first)
        result = check(s, a, post, second)
        self.assertEqual((result['grade'], result['occurred_at'], result['achieved']), ('B', None, True))
        for bad in (dict(lastPlayAt=first['lastPlayAt']),
                    dict(state='missing'), dict(parent='other')):
            self.assertEqual(check(s, a, post, dict(second, **bad))['grade'], 'Unknown')
        stale = advance(a, dict(first, lastPlayAt=a['lastPlayAt']))
        self.assertFalse(check(s, a, stale, second)['achieved'])
        early = advance(a, dict(first, captureStart='2026-12-01 09:59:00'))
        self.assertFalse(check(s, a, early, second)['achieved'])
        missing = dict(second, record=dict(second['record'], stage_cnt=None))
        self.assertFalse(check(s, a, post, missing)['achieved'])

    def test_source_crown_icon_conflict_and_no_crown_left(self):
        for g in (grant(source='hiroba', _hiroba_crown='gold'), grant(dondaful_combo_cnt=2),
                  grant(dondaful_combo_cnt=None)):
            self.assertNotIn('crown', {s['category'] for s in list_candidates(g)})

    def test_frozen_modules_and_preaccepted_target(self):
        old = grant()
        for module, kind, field, threshold in [
            ('pb', 'stable_pb', 'high_score', 900100), ('flag', 'flag_gold', 'best_score_rank', 5),
            ('specialist', 'train_speed', '', None), ('crown', 'full_combo', 'full_combo_cnt', 1)]:
            with self.subTest(module=module):
                card = displayed(old, module, kind, field, threshold, trainingStage='进阶')
                old.actions = lambda: (card,)
                s = spec(old, 'commission')
                a = capture(s, old)
                new = grant(2, hour=12, stage_cnt=9, high_score=900100, best_score_rank=5, full_combo_cnt=1)
                n = capture(s, new)
                self.assertTrue(check(s, a, a, n)['achieved'])
                self.assertEqual(s['action']['actionId'], card['actionId'])
                self.assertIsNone(invalid_reason(s, new))
                new.action_status = lambda action: 'revoked' if action['actionId'] == card['actionId'] else 'available'
                self.assertIsNotNone(invalid_reason(s, new))
                new.eligible.clear()
                self.assertIsNotNone(invalid_reason(s, new))
                if module != 'specialist':
                    self.assertIsNotNone(accept_reason(s, n))
                else:
                    self.assertEqual(spec(old, 'specialist')['kind'], 'progress')
        old.actions = lambda: (dict(card, fingerprint='stale'),)
        self.assertNotIn('commission', {s['category'] for s in list_candidates(old)})

    def test_clear_fc_df_milestones(self):
        for before in range(3):
            old = grant(clear_cnt=int(before >= 1), full_combo_cnt=int(before >= 2))
            s = spec(old, 'crown')
            a = capture(s, old)
            field = ['clear_cnt', 'full_combo_cnt', 'dondaful_combo_cnt'][before]
            kwargs = {key: value for key, value in old.current['songs'][0].items() if key.endswith('_cnt')}
            kwargs.update(stage_cnt=9)
            kwargs[field] = 1
            r = check(s, a, a, capture(s, grant(2, hour=12, **kwargs)))
            self.assertEqual((s['before'], s['after'], r['observed_crown']), (before, before+1, before+1))

    def test_high_water_duplicates_and_unknown_lineage(self):
        old = grant()
        s = spec(old, 'replay')
        a = capture(s, old)
        regressed = advance(a, capture(s, grant(2, hour=11, stage_cnt=3, high_score=700000)))
        rebound = capture(s, grant(3, hour=12))
        self.assertFalse(check(s, a, regressed, rebound)['achieved'])
        child = grant(2, hour=11, stage_cnt=9)
        for changes in (dict(sequence=None), dict(binding='other'), dict(source='manual'),
                        dict(sourceAccount='other'), dict(topology=['another'])):
            self.assertFalse(check(s, a, a, dict(capture(s, child), **changes))['achieved'])
        child.current['songs'] *= 2
        self.assertEqual(capture(s, child)['state'], 'ambiguous')
        self.assertFalse(check(s, a, a, capture(s, child))['achieved'])
        old.ambiguous_charts = {CHART}
        self.assertEqual(list_candidates(old), [])

    def test_scoped_training_without_a_record_is_not_discovery(self):
        old = grant(rows=[])
        old.actions = lambda: (displayed(old, 'specialist', 'train_speed', '', None, trainingStage='巩固'),)
        self.assertEqual({s['category'] for s in list_candidates(old)}, {'specialist', 'commission'})
        s = spec(old, 'specialist')
        a = capture(s, old)
        self.assertIsNone(accept_reason(s, a))
        n = capture(s, grant(2, hour=11, stage_cnt=1))
        self.assertTrue(check(s, a, a, n)['achieved'])
        extra = capture(s, grant(2, hour=11, stage_cnt=2))
        self.assertFalse(check(s, a, a, extra)['achieved'])
        self.assertFalse(check(s, a, a, dict(n, catalog='another', rawChart='unrelated'))['achieved'])

    def test_stale_postweek_publication_then_late_wahlap_report(self):
        old = grant()
        s = spec(old, 'score_growth')
        a = capture(s, old)
        stale = grant(2)
        stale.current['_meta']['synced_at'] = '2026-12-07 02:01:00'
        previous = advance(a, capture(s, stale))
        n = grant(3, stage_cnt=9, high_score=900100, update_datetime='2026-12-06 22:01:00')
        n.current['_meta']['synced_at'] = '2026-12-09 07:00:00'
        self.assertTrue(check(s, a, previous, capture(s, n))['achieved'])

    def test_missing_or_premet_goals_cannot_start_new_targets(self):
        old = grant()
        s = spec(old, 'score_growth')
        for change in (grant(2, rows=[]), grant(2, high_score=None), grant(2, stage_cnt=9, high_score=900001)):
            self.assertIsNotNone(accept_reason(s, capture(s, change)))

    def test_clock_precision_and_catalog_identity(self):
        old = grant()
        s = spec(old, 'replay')
        a = capture(s, old)
        n = capture(s, grant(2, hour=11, stage_cnt=9))
        self.assertTrue(check(s, a, a, dict(n, catalog='new'))['achieved'])
        for changes in (dict(lastPlayAt='2026-12-02'), dict(catalog='new', rawChart='different'),
                        dict(fingerprint=a['fingerprint'])):
            self.assertFalse(check(s, a, a, dict(n, **changes))['achieved'])

    def test_archive_only_receipts_do_not_create_or_erase_a_chart_observation(self):
        old = grant(source='hiroba')
        s = spec(old, 'replay')
        a = capture(s, old)
        first = dict(capture(s, grant(2, 'hiroba', hour=11, stage_cnt=9)), scoreObject='score-one')
        p = advance(a, first)
        for seq in (3, 4):
            daily = {k: v for k, v in p.items() if k not in ('captureStart', 'verifiedCounters', 'freshChartSnapshot')}
            daily.update(parent=p['publication'], publication=f'p{seq}', sequence=seq)
            self.assertFalse(check(s, a, p, daily)['achieved'])
            p = advance(p, daily)
            self.assertTrue(p['freshChartSnapshot'])
        last = capture(s, grant(5, 'hiroba', hour=12, stage_cnt=10))
        self.assertEqual(check(s, a, p, last)['grade'], 'B')
