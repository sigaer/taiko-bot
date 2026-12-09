"""A version change on one native score snapshot must preserve original receipts."""
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from experience import World, iso
from test_native import action
from taiko_bot.makina.held_progress import read
from taiko_bot.makina.service import settle_for_sheet, sync_sheet_delivery
from taiko_bot.portfolio import policy, r3_facts
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.inputs import revision
from taiko_bot.portfolio.presentation import project_bot
from taiko_bot.portfolio.viewer_detail import project_detail, project_evidence_detail


def training(index, explore=False):
    goal, kind, stage = ('练习基础节奏', 'explore_chart', None) if explore else ('练习节奏 · 巩固', 'train_rhythm', '巩固')
    return dict(action(index), module='specialist', goal=goal, kind=kind, status='基础练习' if explore else '专项练习',
                reason='结构已核验', target=None, lifecycle={}, weak_dimensions=[],
                evidence=dict(summary='练习一次', confidence='中', details=dict(fit=dict(stage=stage),
                              factVersion=r3_facts.VERSION), b4={}))


class RuntimeVersionTests(unittest.TestCase):
    def world(self, **options):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = World(temp.name, **options)
        self.fx = self.w.fx
        return self.w

    def build(self, pool, **options):
        return self.fx.store.query(self.fx.publication['commitId'], digest(self.fx.current), self.fx.current,
            lambda: dict(catalogRevision=revision(self.fx.songs), coreVersion='qa', cohortRevision='qa',
                         modelVersions={'specialist': 'R3', 'facts': r3_facts.VERSION}, scoringAssumption={}, candidatePool=pool,
                         policyVersion=policy.R3), sequence=self.fx.publication['sequence'],
            policy_version=policy.R3, material_key=options.pop('key', 'inputs-v1'), **options)

    def test_freeze_before_ack_and_rollback_preserve_receipts_and_original_material(self):
        self.world()
        store = self.fx.store
        old, receipt = store.held_sheet(), store.held_receipt()
        with sqlite3.connect(store.path) as db:
            immutable = db.execute('SELECT material,baseline FROM batches WHERE id=?', (old['batchId'],)).fetchone()
        rows = [training(6)]
        first = self.build(rows, operation='rotate')
        self.assertNotEqual(first['batchId'], old['batchId'])
        self.assertEqual((store.held_sheet(), store.held_receipt()), (old, receipt))
        self.assertEqual(first['batchId'], self.build(rows)['batchId'])
        refreshed = self.build(rows, key='inputs-v2')
        self.assertNotEqual(first['batchId'], refreshed['batchId'])
        self.w.deliver()
        with self.fx.reader.grant(self.fx.actor) as grant:
            self.assertEqual(grant.action_status(json.loads(receipt['growth'])['pool'][0]['action']), 'available')
        rollback = self.fx.offer(World.pool())
        self.assertNotIn(rollback['batchId'], (old['batchId'], refreshed['batchId']))
        self.assertEqual(store.held_sheet()['batchId'], refreshed['batchId'])
        self.w.play()
        self.fx.offer(World.pool())
        for batch in (old['batchId'], refreshed['batchId']):
            self.assertTrue(any(e['sourceId'] == self.fx.publication['commitId'] for e in store.events(batch)))
        with sqlite3.connect(store.path) as db:
            self.assertEqual(immutable, db.execute('SELECT material,baseline FROM batches WHERE id=?',
                                                  (old['batchId'],)).fetchone())
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_same_line_flag_wins_without_losing_a_slot_or_an_independent_goal(self):
        from taiko_bot.portfolio.batch_selection import select_display
        from taiko_bot.portfolio.inputs import action_id
        pb = [action(i) for i in range(1, 6)]
        badges = []
        for index in (1, 6, 7, 8, 9):
            badge = dict(action(index), module='flag', kind='flag_gold',
                         lifecycle=dict(field='best_score_rank', threshold=5),
                         evidence=dict(details=dict(observedRank=4, targetRank=5, scoreline=900000)))
            badge['actionId'] = action_id(badge)
            badges.append(badge)
        pool = pb + badges
        state = dict(activeIds=[a['actionId'] for a in pool], invalidated=[])
        legacy = select_display(pool, state)
        actual = select_display(pool, dict(state, policyVersion=policy.R3))
        self.assertIn(pb[0], legacy)
        self.assertIn(badges[0], actual)
        self.assertNotIn(pb[0], actual)
        self.assertEqual(len({a['family'] for a in actual}), len(legacy))
        self.assertNotEqual(pb[0]['lifecycle'], badges[0]['lifecycle'])

    def test_single_axes_with_distinct_training_meanings_keep_independent_baselines(self):
        from taiko_bot.makina.continuous_targets import key
        from taiko_bot.makina.display_projection import _goal
        self.world()
        frozen = []
        for kind, name in [('train_high_speed_processing', '高速处理'), ('train_speed', '手速')]:
            row = dict(training(6), kind=kind, goal='练习' + name + ' · 巩固', actionId=kind)
            self.build([row], key=kind)
            self.w.deliver()
            ctx = json.loads(self.fx.store.held_receipt()['growth'])
            spec = next(s for s in ctx['pool'] if s['category'] == 'specialist')
            self.assertTrue(_goal(spec)[2])
            frozen.append(key(spec))
        self.assertNotEqual(*frozen)
        sync_sheet_delivery(self.fx.reader, self.fx.actor, self.fx.player, self.w.engine, self.w.now)
        with sqlite3.connect(self.w.path) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM practice_target WHERE goal_key IN (?,?)',
                                        frozen).fetchone()[0], 2)

    def test_ambiguous_hiroba_badge_has_no_verified_target_transition(self):
        from taiko_bot.makina.evidence import _met
        item = dict(source='hiroba', record=dict(best_score_rank=6), sourceBadge=None)
        predicate = dict(module='flag', kind='flag_gold', lifecycle=dict(field='best_score_rank', threshold=5))
        self.assertTrue(_met(dict(predicate=predicate), item))
        self.assertIsNone(_met(dict(predicate=predicate, factVersion=r3_facts.VERSION), item))

    def test_expired_evidence_and_input_race(self):
        self.world(empty=True)
        rows = [training(1)]
        rows[0]['evidence']['details']['evidenceValidUntil'] = '2021-01-01T00:00:00+00:00'
        from taiko_bot.portfolio import batch
        with patch.object(batch, '_time', return_value='2020-12-01T00:00:00+00:00'):
            a = self.build(rows)
        b = self.build(rows)
        self.assertEqual(b['candidatePool'], [])
        self.assertNotEqual(a['batchId'], b['batchId'])
        from taiko_bot.portfolio import service
        with patch.dict(os.environ, TAIKO_RECOMMENDATION_POLICY=policy.R3), \
             patch.object(policy, 'material_key', side_effect=['a', 'b']), \
             patch.object(service, 'calculate', return_value=a):
            with self.assertRaisesRegex(ValueError, 'inputs changed'):
                service.query(self.fx.batches, self.fx.player, self.fx.publication, self.fx.current,
                              self.fx.songs, self.w.now)
        self.assertIsNone(self.fx.store.held_receipt())

    def test_conflicting_zero_attempt_record_cannot_certify_an_r3_score(self):
        from taiko_bot.makina.evidence import _met, goal_measurement
        from taiko_bot.portfolio.outcomes import observe
        spec = dict(factVersion=r3_facts.VERSION,
                    predicate=dict(module='pb', lifecycle=dict(field='high_score', threshold=760000)))
        raw = dict(song_no=2, level=4, stage_cnt=0, high_score=803000)
        chart = 'song:2:course:4'
        item = observe(dict(_meta=dict(source='wahlap'), songs=[raw]), [chart], require_unique=True)[chart]
        self.assertEqual(item['state'], 'ambiguous')
        self.assertIsNone(goal_measurement(spec, item, 'high_score'))
        self.assertIsNone(_met(spec, item))

    def test_sixth_slot_survives_ack_reopen_settlement_and_rotation(self):
        w = self.world(empty=True)
        fx = self.fx
        pool = [training(i, explore=True) for i in range(1, 10)]
        # An already acknowledged six-card legacy sheet must still settle all
        # its goals, although every new selection now has at most four cards.
        def material():
            return dict(catalogRevision=revision(fx.songs), coreVersion='qa', cohortRevision='qa',
                        modelVersions={'facts': r3_facts.VERSION}, scoringAssumption={}, candidatePool=pool,
                        policyVersion=policy.R3, displayPolicy=dict(version='display-r3.2', limit=6))
        def offer(**options):
            return fx.store.query(fx.publication['commitId'], digest(fx.current), fx.current, material,
                                  sequence=fx.publication['sequence'], policy_version=policy.R3,
                                  material_key='six', **options)
        batch = offer()
        ids = [a['actionId'] for a in pool[:6]]
        with fx.store._transaction() as db:
            state = json.loads(db.execute('SELECT state FROM batches WHERE id=?', (batch['batchId'],)).fetchone()[0])
            state.update(displayIds=ids, assignedIds=sorted(set(state['assignedIds']) | set(ids)))
            db.execute('UPDATE batches SET state=? WHERE id=?', (json.dumps(state), batch['batchId']))
        batch = dict(batch, displayActions=pool[:6])
        self.assertEqual(len(ids), 6)
        self.assertIsNone(fx.store.held_sheet())
        w.deliver()
        receipt = fx.store.held_receipt()
        self.assertEqual(json.loads(receipt['actions']), ids)
        sync_sheet_delivery(fx.reader, fx.actor, fx.player, w.engine, w.now)
        sixth = batch['displayActions'][5]
        self.assertEqual(sixth['actionId'], ids[5])
        song = int(sixth['family'].split(':')[1])
        w.rows.append(dict(song_no=song, level=4, high_score=803000, best_score_rank=4,
                           clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0,
                           stage_cnt=1, update_datetime=iso(w.now + 10)))
        w.now += 20
        w.publish(w.now)
        next_batch = offer(operation='rotate', previous_families=[a['family'] for a in batch['displayActions']])
        self.assertLessEqual(len(project_bot(next_batch).action_ids), 4)
        self.assertNotEqual(batch['batchId'], next_batch['batchId'])
        self.assertEqual(fx.store.held_receipt(), receipt)
        settle_for_sheet(fx.reader, fx.actor, fx.player, w.engine, w.now)
        with fx.reader.grant(fx.actor) as grant:
            progress = read(grant, w.path, batch['batchId'], ids, w.now)
        self.assertEqual(set(progress), set(ids))
        self.assertEqual(progress[ids[5]]['state'], 'achieved')
        self.assertEqual(sum(p['state'] == 'achieved' for p in progress.values()), 1)
        w.deliver()
        self.assertEqual(fx.store.held_sheet()['batchId'], next_batch['batchId'])
        for _ in range(2):
            sync_sheet_delivery(fx.reader, fx.actor, fx.player, w.engine, w.now)
        with sqlite3.connect(w.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM practice_event WHERE kind='goal'").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM weekly_reward_opportunity "
                                        "WHERE slot IS NOT NULL").fetchone()[0], 1)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(), ('ok',))
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])

    def test_bot_acknowledges_only_four_of_six_viewer_cards(self):
        from taiko_bot.makina.sheet_delivery import prepare
        from taiko_bot.portfolio.display_capacity import VERSION
        w = self.world(empty=True)
        fx = self.fx
        pool = [training(i, explore=True) for i in range(1, 10)]
        batch = fx.store.query(fx.publication['commitId'], digest(fx.current), fx.current,
            lambda: dict(catalogRevision=revision(fx.songs), coreVersion='qa', cohortRevision='qa',
                         modelVersions={'facts': r3_facts.VERSION}, scoringAssumption={}, candidatePool=pool,
                         policyVersion=policy.R3, displayPolicy=dict(version=VERSION, limit=6)),
            sequence=fx.publication['sequence'], policy_version=policy.R3, material_key='shared-six')
        self.assertEqual(len(batch['displayActions']), 6)
        ids = list(project_bot(batch).action_ids)
        self.assertEqual(len(ids), 4)
        with fx.reader.grant(fx.actor) as grant:
            context = prepare(grant, batch['batchId'], ids)
            self.assertEqual({s['action']['actionId'] for s in context['pool']}, set(ids))
            grant._batch.deliver(batch['batchId'], ids, record_sheet=True, growth=context, timestamp=iso(w.now))
        sync_sheet_delivery(fx.reader, fx.actor, fx.player, w.engine, w.now)
        self.assertEqual(json.loads(fx.store.held_receipt()['actions']), ids)
        with sqlite3.connect(w.path) as db:
            actual = {row[0] for row in db.execute('SELECT DISTINCT action FROM practice_target_exposure')}
        self.assertEqual(actual, set(ids))

    def test_public_and_local_practice_recover_settle_and_display_from_verified_play(self):
        w = self.world(empty=True)
        pool = [training(1, explore=True), training(2)]
        batch = self.build(pool)
        self.assertEqual(set(project_bot(batch).action_ids), {a['actionId'] for a in pool})
        self.assertEqual(batch['rotationState']['displayTiers'][pool[0]['actionId']], 'D')
        for a in pool:
            self.assertTrue(project_detail(a).card.goal)
            meta = dict(batchId=batch['batchId'], sourcePublicationId=self.fx.publication['commitId'],
                        fingerprint=digest(self.fx.current), evidenceRevision=batch['evidenceRevision'],
                        modelVersions=batch['modelVersions'], record={})
            self.assertEqual(project_evidence_detail(a, meta)['schemaVersion'], 2)
        w.deliver()
        w.deliver()
        sync_sheet_delivery(self.fx.reader, self.fx.actor, self.fx.player, w.engine, w.now)
        with self.fx.reader.grant(self.fx.actor) as grant:
            status = read(grant, w.path, batch['batchId'], [a['actionId'] for a in pool], w.now)
            self.assertEqual({v['state'] for v in status.values()}, {'pending'})
        for i in (1, 2):
            w.rows.append(dict(song_no=i, level=4, high_score=803000, best_score_rank=4,
                               clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0,
                               stage_cnt=1, update_datetime=iso(w.now + 10)))
        w.now += 20
        w.publish(w.now)
        settle_for_sheet(self.fx.reader, self.fx.actor, self.fx.player, w.engine, w.now)
        with self.fx.reader.grant(self.fx.actor) as grant:
            status = read(grant, w.path, batch['batchId'], [a['actionId'] for a in pool], w.now)
            self.assertEqual({v['state'] for v in status.values()}, {'achieved'})
        with sqlite3.connect(w.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM practice_target WHERE status='completed'").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM weekly_reward_opportunity WHERE slot IS NOT NULL").fetchone()[0], 2)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchall(), [('ok',)])
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
