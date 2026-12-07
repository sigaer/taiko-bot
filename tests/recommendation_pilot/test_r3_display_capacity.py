from collections import Counter
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import TestCase

from taiko_bot.portfolio import batch_selection, display_capacity, policy, r3_facts
from taiko_bot.portfolio.contracts import QUOTAS
from test_batch_r21 import action


def size(rows):
    # The generator projects these facts onto its reconciled CN catalog.
    facts, _, _ = r3_facts.project(dict(_meta=dict(source='wahlap', source_account='7'), songs=rows),
                                    '7', datetime(2026, 12, 6, tzinfo=timezone.utc))
    charts = [SimpleNamespace(chart_id=cid, family=f"song:{r['song_no']}", course=r['level'],
                              current_pb=r.get('high_score'), record=r)
              for cid, r in facts.items() if r['song_no'] < 1000]
    return display_capacity.freeze(charts, 'wahlap', [])


def records(n):
    return [dict(song_no=i+1, level=4, high_score=800000, stage_cnt=1) for i in range(n)]


def choose(pool, capacity=None, **state):
    args = dict(activeIds=[], invalidated=[], policyVersion=policy.R3, **state)
    if capacity is not None:
        args['displayPolicy'] = dict(limit=capacity, version=display_capacity.VERSION)
    return batch_selection.select_display(pool, args)


class DisplayCapacityTests(TestCase):
    def test_bands(self):
        for n, limit in [(0,4),(9,4),(29,4),(30,4),(51,4),(59,4),(60,4),(115,4),(178,4)]:
            with self.subTest(n=n):
                meta = size(records(n))
                self.assertEqual((meta['validCharts'], meta['independentFamilies'], meta['limit']), (n,n,limit))

    def test_duplicate_plays_conflicts_unbound_missing_and_other_courses(self):
        rows = records(29)
        rows[0]['stage_cnt'] = 100
        rows += [rows[0].copy()] * 15
        rows += [dict(rows[0], song_no=1001), dict(rows[0], song_no=30, high_score=-1, stage_cnt=0),
                 dict(rows[0], song_no=31, stage_cnt=0), dict(rows[0], song_no=32, level=8),
                 dict(rows[0], song_no=33), dict(rows[0], song_no=33, high_score=830000)]
        self.assertEqual(size(rows)['limit'], 4)
        meta = size([*rows, dict(rows[0], level=3)])
        self.assertEqual((meta['validCharts'], meta['independentFamilies'], meta['courses'], meta['limit']),
                         (30,29,{'3':1,'4':29},4))
        charts = [SimpleNamespace(chart_id=str(i), family='same', course=4, current_pb=810000, record={})
                  for i in range(60)]
        self.assertEqual(display_capacity.freeze(charts, 'wahlap', [])['limit'], 4)
        self.assertEqual(display_capacity.freeze(charts, 'unknown', [])['validCharts'], 0)

    def test_old_capacity_metadata_cannot_expand_the_four_by_four_selection(self):
        pool = [action(m, i+20*j) for j,m in enumerate(QUOTAS) for i in range(1,5)]
        pool += [action('pb',99),action('pb',100),action('pb',101),action('flag',99),action('flag',102),
                 action('specialist',103),action('crown',104)]
        before, after = choose(pool), choose(pool,6)
        for module in QUOTAS:
            self.assertEqual([a for a in before if a['module']==module],
                             [a for a in after if a['module']==module][:4])
        self.assertEqual(before, after)
        self.assertEqual(Counter(a['module'] for a in after),dict(pb=4,flag=4,specialist=4,crown=4))
        self.assertEqual(len(after),len({a['family'] for a in after}))
        self.assertTrue(all(a in pool for a in after))

    def test_legacy_readiness_and_rotation(self):
        pool = [action('pb',i) for i in range(30)]
        pool.insert(4,action('pb',40,'blocked'))
        first = choose(pool,6)
        self.assertEqual(len(first),4)
        self.assertNotIn(pool[4],first)
        frozen = dict(activeIds=[],invalidated=[],displayPolicy={'version':'old','limit':6},policyVersion=policy.R3)
        self.assertEqual(batch_selection.select_display(pool,frozen), choose(pool))
        rotated = choose(pool,6,displayIds=[a['actionId'] for a in first],
                         lastShown={a['family']:1 for a in first})
        self.assertFalse({a['family'] for a in first} & {a['family'] for a in rotated})

    def test_same_publication_new_capacity_only_applies_to_new_batch(self):
        import json
        from pathlib import Path
        import sqlite3
        from tempfile import TemporaryDirectory
        from taiko_bot.portfolio.batch import BatchStore
        from test_batch_r21 import material, score

        with TemporaryDirectory() as tmp:
            store = BatchStore(Path(tmp), '7')
            def create(version, new):
                def build():
                    result = dict(material(), policyVersion=policy.R3)
                    if new:
                        result['displayPolicy'] = dict(version=display_capacity.VERSION, limit=6)
                    return result
                return store.query('pub', 'fp', score(900000), build, policy_version=policy.R3,
                                   material_key=version, sequence=1)
            old = create('old', False)
            old_ids = old['rotationState']['displayIds']
            store.deliver(old['batchId'], old_ids, record_sheet=True)
            held = store.held_sheet()
            with sqlite3.connect(store.path) as db:
                original = db.execute('select material,baseline from batches where id=?',(old['batchId'],)).fetchone()
            new = create('new', True)
            self.assertNotEqual(old['batchId'], new['batchId'])
            self.assertEqual(len(old_ids), 16)
            self.assertEqual(len(new['displayActions']), 16)
            self.assertEqual(held,store.held_sheet())
            with sqlite3.connect(store.path) as db:
                self.assertEqual(original,db.execute('select material,baseline from batches where id=?',
                                                     (old['batchId'],)).fetchone())
                frozen, state = db.execute('select material,state from batches where id=?',(new['batchId'],)).fetchone()
                self.assertEqual(json.loads(frozen)['displayPolicy'], json.loads(state)['displayPolicy'])
            for m in QUOTAS:
                prefix = [a for a in old['displayActions'] if a['module']==m]
                self.assertEqual(prefix, [a for a in new['displayActions'] if a['module']==m][:4])

    def test_extra_public_practice_does_not_contribute_to_ready_quota(self):
        from taiko_bot.recommendation_pilot.actionability import evaluate, target_hash
        from test_actionability_r11 import score_fixture

        pool = []
        for i in range(6):
            row = action('pb', i + 1)
            goal, evidence, now = score_fixture()
            goal.update(canonicalChartId=row['chart_id'], target_score=950000 if i == 0 else 970000)
            goal['targetHash'] = target_hash(goal)
            evidence['scope']['canonicalChartId'] = evidence['prediction']['canonicalChartId'] = row['chart_id']
            row['target'] = goal['target_score']
            check = evaluate(goal, evidence, as_of=now)
            row['evidence'] = dict(b4=dict(action=goal, actionability=check, familyId=row['family']),
                                   details=dict(classification=dict(group='B', reason='audited', contractRef='B4')))
            pool.append(row)
        for i in range(6):
            row = action('specialist', i + 10)
            row['kind'] = 'explore_chart'
            pool.append(row)
        shown = choose(pool, 6)
        tiers = batch_selection.visible_tiers(shown)
        priority = [a for a in shown if tiers[a['actionId']] == 'A']
        self.assertEqual(len(priority), 2)
        self.assertEqual(sum(batch_selection.readiness(a) == 'ready_now' for a in priority), 1)
        self.assertEqual(Counter(tiers.values()), {'A': 2, 'B': 2, 'D': 4})

    def test_four_by_four_rotation_reuses_an_existing_frozen_pool(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from taiko_bot.portfolio.batch import BatchStore
        from test_batch_r21 import material, score
        with TemporaryDirectory() as tmp:
            store = BatchStore(Path(tmp), '7', makina_root=None)
            result = dict(material(), policyVersion=policy.R3,
                          displayPolicy=dict(version=display_capacity.VERSION, limit=6))
            first = store.query('pub', 'fp', score(900000), lambda: result,
                                policy_version=policy.R3, material_key='unchanged', sequence=1)
            def never_rebuild():
                self.fail('A display-only change must not rebuild score predictions')
            next_batch = store.query('pub', 'fp', score(900000), never_rebuild, operation='rotate',
                                     policy_version=policy.R3, material_key='unchanged', sequence=1)
            self.assertEqual(first['batchId'], next_batch['batchId'])
            self.assertEqual(Counter(a['module'] for a in next_batch['displayActions']), dict.fromkeys(QUOTAS, 4))

    def test_old_six_card_sheet_reads_as_four_but_settlement_keeps_all_delivered_goals(self):
        from copy import deepcopy
        from taiko_bot.portfolio.presentation import project_bot, project_held
        pool = [action(module, i + 20 * j) for j, module in enumerate(QUOTAS) for i in range(1, 7)]
        batch = dict(displayActions=pool, displayPolicy=dict(limit=6))
        original = deepcopy(batch)
        for shown in (project_bot(batch), project_held(batch, {})):
            self.assertEqual(len(shown.action_ids), 16)
            self.assertTrue(all(len(section.cards) == 4 for section in shown.sections))
        facts = {a['actionId']: dict(state='achieved') for a in pool}
        settled = project_held(batch, facts, settlement=True)
        self.assertEqual(sum(len(section.cards) for section in settled.sections), 24)
        self.assertEqual(batch, original)

    def test_frozen_depth_counts_only_offered_current_families(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from taiko_bot.portfolio.batch import BatchStore
        from test_batch_r21 import material, score
        with TemporaryDirectory() as tmp:
            store = BatchStore(Path(tmp), '7')
            result = dict(material(), policyVersion=policy.R3)
            result['displayPolicy'] = display_capacity.freeze([], 'wahlap', result['candidatePool'])
            allowed = {a['chart_id'] for a in result['candidatePool'][:2]}
            batch = store.query('pub', 'fp', score(900000), lambda: result, policy_version=policy.R3,
                                material_key='new', sequence=1, eligible=allowed)
            self.assertEqual(batch['displayPolicy']['candidateFamilies'], dict.fromkeys(QUOTAS, 2))
            self.assertEqual(batch['rotationState']['displayPolicy'], batch['displayPolicy'])


class PanelMaskTests(TestCase):
    def test_high_resolution_panel_and_small_capsule_have_identical_pixels(self):
        from PIL import Image
        from taiko_bot.portfolio.sheet_image import _round, _rounded_mask
        for size, radius, alpha in [((1000,658),30,64),((990,789),25,255),((97,46),23,255)]:
            old = Image.new('RGB',size,'white')
            old.paste('black',(0,0,*size),_rounded_mask(size,radius,alpha,3))
            new = Image.new('RGB',size,'white')
            _round(new,(0,0,*size),radius,'black',alpha=alpha)
            self.assertEqual(new.tobytes(),old.tobytes())
