"""Synthetic, same-input M0 comparisons and preference-to-delivery checks."""
from collections import Counter
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from types import ModuleType
import unittest
from unittest.mock import patch

from experience import World
from taiko_bot.makina.qq import parse
from taiko_bot.makina.service import _prepare, sync_sheet_delivery
from taiko_bot.portfolio import batch_selection, display_capacity, policy, practice_preferences as prefs
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.contracts import QUOTAS
from taiko_bot.portfolio.presentation import project_bot, project_held, project_viewer


def pool():
    actions = []
    for module_index, module in enumerate(QUOTAS):
        for i in range(60):
            chart = module_index * 100 + i + 1
            kind = ('explore_chart' if i >= 30 else 'train_complex') if module == 'specialist' else {
                'pb': 'stable_pb', 'flag': 'flag_jinya', 'crown': 'full_combo'}[module]
            actions.append(dict(actionId=f'{module}-{i}', chart_id=f'song:{chart}:course:4',
                module=module, family=f'song:{chart}', kind=kind, title=f'合成曲{chart}', stars=9, course=4,
                currentScore=800000, target=900000 if module in ('pb', 'flag') else None,
                status='已通关', goal={'pb': '稳定达到 900,000 分', 'flag': '取得金雅',
                    'crown': '取得全连 FC', 'specialist': '练习复合 · 进阶'}[module],
                lifecycle={}, evidence=dict(details=dict(fit=dict(stage=('巩固', '进阶', '挑战')[i % 3])), b4={})))
    return actions


def material():
    return dict(candidatePool=pool(), catalogRevision='synthetic', cohortRevision='synthetic',
                coreVersion='qa', modelVersions={}, scoringAssumption={})


def state(preferences=None, **extra):
    return dict(activeIds=[], invalidated=[], practicePreferences=preferences or dict(prefs.DEFAULT), **extra)


class PreferenceSelectionTests(unittest.TestCase):
    def test_nonuniform_sheet_renders_every_acknowledged_song(self):
        from taiko_bot.portfolio import sheet_image
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        fonts = root / 'assets/fonts'
        fonts.mkdir(parents=True)
        for name in ('FZPW_GBK.ttf', 'DDFont.ttf'):
            shutil.copyfile('/usr/share/fonts/SourceHanSansCN-Medium.otf', fonts / name)
        saved = dict(focus='皇冠', intensity='挑战')
        chosen = batch_selection.select_display(pool(), state(saved))
        sheet = project_bot(dict(displayActions=chosen, displayLimits=prefs.limits(saved, 4)))
        painted = []
        original = sheet_image._panel
        def panel(image, draw, assets, section, rows, *args, **kwargs):
            painted.extend(card.action_id for card in section.cards)
            self.assertEqual(len(rows), len(section.cards))
            return original(image, draw, assets, section, rows, *args, **kwargs)
        with patch.object(sheet_image, 'ROOT', root), patch.object(sheet_image, '_panel', panel):
            picture = sheet_image.render_image(sheet, assets=root / 'assets')
        self.assertEqual(tuple(painted), sheet.action_ids)
        self.assertEqual(len(painted), 16)
        (Path(os.environ['QA_EVIDENCE_DIR']) / 'preferences-crown-challenge.png').write_bytes(picture)

    def test_default_matches_immutable_m0_for_identical_inputs(self):
        path = Path(__file__).resolve().parents[1] / 'recommendation_pilot/fixtures/selection_m0.py.txt'
        source = path.read_bytes()
        self.assertEqual(hashlib.sha256(source).hexdigest(),
                         '117e23c83b6be00771dfa63319387cf43eb3b26ed3caf9964f51057a1f6b7b98')
        m0 = ModuleType('taiko_bot.portfolio.selection_m0')
        m0.__package__ = 'taiko_bot.portfolio'
        exec(compile(source, str(path), 'exec'), m0.__dict__)
        cases = 0
        for version in (policy.LEGACY, policy.R3):
            for capacity in (4, 5, 6):
                for shared in (False, True):
                    actions = pool()
                    if shared:
                        for i, action in enumerate(actions):
                            action['family'] = f'shared-{i % 60}'
                    for i, action in enumerate(actions):
                        ready = ('ready_now', 'reasonable_stretch', 'insufficient', None)[i % 4]
                        action['evidence']['b4'] = dict(actionability=dict(readiness=ready)) if ready else {}
                        if action['module'] == 'flag':
                            action['evidence']['details']['flagChallengeFit'] = dict(band=('Growth', 'Stretch')[i % 2])
                    args = state(policyVersion=version, displayPolicy=dict(version=display_capacity.VERSION, limit=capacity))
                    args['invalidated'] = [a['actionId'] for a in actions[::11]]
                    args['activeIds'] = [a['actionId'] for a in batch_selection.select(actions, set(args['invalidated']))]
                    before = deepcopy(actions)
                    for rotation in range(3):
                        expected = m0.select_display(actions, deepcopy(args))
                        actual = batch_selection.select_display(actions, deepcopy(args))
                        self.assertEqual(actual, expected)
                        args.update(displayIds=[a['actionId'] for a in actual],
                                    lastShown={a['family']: rotation for a in actual})
                        cases += 1
                    self.assertEqual(actions, before)
        (Path(os.environ['QA_EVIDENCE_DIR']) / 'preferences-m0.json').write_text(json.dumps(dict(cases=cases, differences=0)))

    def test_all_directions_change_the_actual_delivered_composition(self):
        for focus in ('探索', '成绩', '专项', '皇冠'):
            with self.subTest(focus=focus):
                saved = dict(focus=focus, intensity='均衡')
                chosen = batch_selection.select_display(pool(), state(saved))
                limits = prefs.limits(saved, 4)
                self.assertEqual(Counter(a['module'] for a in chosen), limits)
                self.assertEqual(len(chosen), 16)
                specialist = [a for a in chosen if a['module'] == 'specialist']
                if focus in ('探索', '专项'):
                    self.assertTrue(all((a['kind'] == 'explore_chart') == (focus == '探索') for a in specialist))
                batch = dict(batchId='qa', displayActions=chosen, displayLimits=limits)
                for projected in (project_bot(batch), project_held(batch, {})):
                    self.assertEqual({s.module: len(s.cards) for s in projected.sections}, limits)
                self.assertEqual({s.module: len(s.cards) for s in project_viewer(batch).sections},
                                 limits)

    def test_intensity_changes_stages_without_rewriting_actions(self):
        original = pool()
        shown = {}
        for intensity in ('轻松', '均衡', '挑战'):
            saved = dict(focus='均衡', intensity=intensity)
            shown[intensity] = batch_selection.select_display(original, state(saved))
            self.assertEqual(len(shown[intensity]), 16)
            self.assertTrue(all(a in original for a in shown[intensity]))
        light = sum(prefs.stage(a) for a in shown['轻松'])
        challenge = sum(prefs.stage(a) for a in shown['挑战'])
        self.assertLess(light, challenge)
        self.assertEqual(original, pool())

    def test_every_preference_keeps_admission_caps_and_distinct_families(self):
        actions = pool()
        for i, a in enumerate(actions):
            ready = ('ready_now', 'reasonable_stretch', 'insufficient')[i % 3]
            a['evidence']['b4'] = dict(actionability=dict(readiness=ready))
            if a['module'] == 'flag':
                a['evidence']['details']['flagChallengeFit'] = dict(band='Stretch' if i % 2 else 'Growth')
        for focus in prefs.CONFIG['focus']:
            for intensity in prefs.CONFIG['intensities']:
                args = state(dict(focus=focus, intensity=intensity))
                for _ in range(2):
                    chosen = batch_selection.select_display(actions, args)
                    self.assertTrue(chosen)
                    self.assertEqual(len({a['family'] for a in chosen}), len(chosen))
                    self.assertTrue(all(batch_selection.readiness(a) in ('ready_now', 'reasonable_stretch') for a in chosen))
                    self.assertLessEqual(sum(a['module'] == 'flag' and
                        a['evidence']['details']['flagChallengeFit']['band'] == 'Stretch' for a in chosen), 2)
                    previous = {a['family'] for a in actions if a['actionId'] in args.get('displayIds', ())}
                    self.assertTrue(previous.isdisjoint(a['family'] for a in chosen))
                    args.update(displayIds=[a['actionId'] for a in chosen], lastShown={a['family']: 0 for a in chosen})


class PreferenceLifecycleTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.growth = self.root / 'growth'
        self.growth.mkdir()
        self.store = BatchStore(self.root / 'batches', '7', makina_root=self.growth)
        self.current = dict(_meta=dict(source='wahlap', source_account='7'), songs=[])

    def save(self, focus='均衡', intensity='均衡', player='7'):
        with sqlite3.connect(self.growth / 'growth.sqlite3') as db:
            db.execute('CREATE TABLE IF NOT EXISTS practice_preferences('
                       'player TEXT PRIMARY KEY, practice_focus TEXT, challenge_intensity TEXT, preference_updated_at INTEGER)')
            db.execute('INSERT OR REPLACE INTO practice_preferences VALUES(?,?,?,1)', (player, focus, intensity))

    def query(self, op='query', publication='p1', verify=None):
        return self.store.query(publication, publication, self.current, material, operation=op, verify=verify)

    def test_saved_preferences_wait_for_rotation_across_queries_and_publications(self):
        first = self.query()
        ids = project_bot(first).action_ids
        self.store.deliver(first['batchId'], ids, record_sheet=True)
        held = self.store.held_sheet()
        self.save('皇冠', '轻松')
        with patch.object(prefs, 'saved', side_effect=AssertionError('read pending preferences')):
            self.assertEqual(self.query()['displayActions'], first['displayActions'])
            generated = self.query('publication', 'p2')
            self.assertIsNone(generated)
            with sqlite3.connect(self.store.path) as db:
                self.assertEqual(db.execute('SELECT snapshot FROM batches').fetchall(), [('p1',)])
        self.assertEqual(self.store.held_sheet(), held)
        rotated = self.query('rotate', 'p2')
        self.assertEqual(rotated['rotationState']['practicePreferences'], dict(focus='皇冠', intensity='轻松'))
        self.assertEqual(len(project_bot(rotated).action_ids), 16)
        self.assertEqual(self.store.held_sheet(), held)  # generation is not delivery
        self.store.deliver(rotated['batchId'], project_bot(rotated).action_ids, record_sheet=True)
        self.assertEqual(len(project_held(self.store.held_sheet(), {}).action_ids), 16)
        self.assertEqual(Counter(a['module'] for a in self.store.held_sheet()['displayActions'])['crown'], 6)

    def test_first_use_reads_selected_account_and_missing_storage_creates_nothing(self):
        self.assertEqual(prefs.saved(self.root / 'absent', '7'), prefs.DEFAULT)
        self.assertFalse((self.root / 'absent').exists())
        self.save('成绩', '挑战', player='8')
        first = self.query()
        self.assertEqual(first['rotationState']['practicePreferences'], prefs.DEFAULT)
        other = BatchStore(self.root / 'batches', '8', makina_root=self.growth)
        batch = other.query('p1', 'p1', self.current, material)
        self.assertEqual(batch['rotationState']['practicePreferences'], dict(focus='成绩', intensity='挑战'))

    def test_reverting_to_balanced_and_failed_verification_preserve_receipts(self):
        self.save('专项', '挑战')
        first = self.query()
        self.store.deliver(first['batchId'], project_bot(first).action_ids, record_sheet=True)
        held = self.store.held_sheet()
        self.save()
        validations = iter((None, PermissionError('revoked')))
        def verify():
            error = next(validations)
            if error:
                raise error
        with self.assertRaises(PermissionError):
            self.query('rotate', verify=verify)
        self.assertEqual(self.query()['rotationState']['practicePreferences'], dict(focus='专项', intensity='挑战'))
        self.assertEqual(self.store.held_sheet(), held)
        balanced = self.query('rotate')
        self.assertEqual(balanced['rotationState']['practicePreferences'], prefs.DEFAULT)
        self.assertEqual(balanced['displayLimits'], {})
        self.assertEqual(self.store.held_sheet(), held)


class PreferenceExperienceTests(unittest.TestCase):
    def test_buttons_settings_and_current_practice_progress(self):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        world = World(scratch.name, spare=True)
        with world.fx.reader.grant(world.fx.actor) as grant:
            sync_sheet_delivery(world.fx.reader, world.fx.actor, world.fx.player, world.engine, world.now)
            reply = _prepare(world.engine, grant, parse('makina'), world.now).reply
            pick = _prepare(world.engine, grant, parse(dict(reply.controls)['挑首歌']), world.now).reply
            settings = _prepare(world.engine, grant, parse(dict(pick.controls)['练习偏好']), world.now).reply
        self.assertIn(('挑首歌', 'makina 挑首歌'), reply.controls)
        self.assertIn(('练习偏好', 'makina 偏好'), pick.controls)
        # Both settings remain reachable through the song menu.
        self.assertIn('makina 强度', str(settings.controls))
        self.assertIn('makina 方向', str(settings.controls))
        self.assertLessEqual(len(reply.controls), 10)
        # Persist a real partial advance before changing either preference.
        world.now += 60
        row = next(r for r in world.rows if r['song_no'] == 2)
        row['high_score'] = 870000
        row['stage_cnt'] += 1
        from experience import iso
        row['update_datetime'] = iso(world.now - 10)
        world.publish(world.now - 5)
        with world.fx.reader.grant(world.fx.actor) as grant:
            _prepare(world.engine, grant, parse('makina'), world.now)
        held = world.fx.store.held_sheet()
        def progress():
            with sqlite3.connect(world.path) as db:
                return {table: db.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall()
                        for table in ('practice_target', 'practice_observation', 'reward', 'weekly_reward_opportunity')}
        before = progress()
        for text in ('makina 方向 皇冠', 'makina 强度 挑战'):
            with world.fx.reader.grant(world.fx.actor) as grant:
                reply = _prepare(world.engine, grant, parse(text), world.now).reply
            self.assertIn('下次「推荐歌曲 换一批」生效', reply.text)
            self.assertIn('当前目标和进度保留', reply.text)
            self.assertTrue(any('已选' in label for label, _ in reply.controls))
        self.assertEqual(progress(), before)
        self.assertEqual(world.fx.store.held_sheet(), held)
        self.assertEqual(prefs.saved(world.path.parent, world.fx.player), dict(focus='皇冠', intensity='挑战'))
