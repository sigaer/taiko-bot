"""Same-chart intent arbitration over synthetic admitted goals and public shapes."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from itertools import permutations
import json
import os
from pathlib import Path
from types import ModuleType
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from taiko_bot.portfolio import generator, r3_special
from taiko_bot.portfolio.contracts import ChartContext
from taiko_bot.portfolio.inputs import action_row
from taiko_bot.portfolio.specialist_direction import assessment, resolve, support, VERSION

HASH = '1' * 64
CID = 'song:1:course:4'


def chart(cid=CID, family=None):
    return ChartContext(cid, family or cid, 'Synthetic chart', 4, 9, 800000,
                        dict(good_cnt=900, ok_cnt=90, ng_cnt=10), dict(rhythm=dict(sourceHash=HASH)))


def structure(cid=CID, *, speed=1.1, complex=3., stamina=2.):
    def physical(axis, margin):
        coverage = dict(speed=.15, complex=.10, stamina=.20)[axis]
        seconds = dict(speed=8, complex=5, stamina=10)[axis]
        return dict(supported=True, duration=seconds*margin, coverage=min(1., coverage*margin), metrics=dict(
            longestSectionSeconds=dict(speed=5, complex=5, stamina=7)[axis]*margin,
            longestFastMeasures=3*margin, longestMixedNotes=12*margin))
    return dict(id=cid, sourceHash=HASH,
                stimulus=dict(status='available', chart_id=cid, source_hash=HASH,
                              dimensions={axis: physical(axis, value) for axis, value in
                                          dict(speed=speed, complex=complex, stamina=stamina).items()}))


def action(axis, cid=CID, *, weak=False, source='deep', load=.92, reasons=()):
    return dict(chart_id=cid, family=cid, actionId=f'{cid}/{axis}/{source}', module='specialist',
                title='Synthetic chart', course=4, stars=9, kind='train_'+axis,
                status='本谱已有实绩', goal=f'练习{axis} · 巩固', reason='合成结构与负荷证据',
                lifecycle={}, target=None, challenge=None, weak_dimensions=[axis] if weak else [],
                evidence=dict(confidence='中', b4={}, summary='合成专项', details=dict(
                    sourceHash=HASH, dimension=axis, model='full-catalog-v2' if source == 'deep' else 'single-axis-r3',
                    evidenceType='same-chart', fit=dict(source='direct', stage='巩固', load=load, reasons=list(reasons)))))


def profile(**deficits):
    return {axis: dict(coverage=40, relativeDeficit=value) for axis, value in deficits.items()}


def m0(name, expected):
    path = Path(__file__).parent / 'fixtures' / f'specialist_{name}_m0.py.txt'
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == expected
    module = ModuleType('taiko_bot.portfolio._specialist_'+name+'_m0')
    module.__package__ = 'taiko_bot.portfolio'
    exec(compile(raw, str(path), 'exec'), module.__dict__)
    return module


class DirectionTests(unittest.TestCase):
    def test_r3_prepare_requests_every_native_direction_before_fusion(self):
        from taiko_bot.portfolio import r3_generator
        from taiko_bot.portfolio.acceptance import digest
        current = dict(songs=[])
        at = datetime(2026, 12, 11, tzinfo=timezone.utc)
        with patch.object(r3_generator, 'read', return_value={}), \
                patch.object(r3_generator, 'load_material', return_value=(dict(catalogRevision='synthetic'), {}, {})), \
                patch.object(r3_generator.r3_facts, 'project', return_value=({}, set(), {})), \
                patch.object(generator, '_charts', return_value=({}, {}, {}, {})), \
                patch.object(r3_special, 'prepare', return_value=None), \
                patch.object(r3_generator, '_v2_profile', return_value=({}, {}, {}, {})), \
                patch.object(r3_generator, 'player_inputs', return_value={}), \
                patch.object(generator, '_specialist', return_value=[]) as native:
            r3_generator.prepare('/synthetic', 'unit', 'publication', digest(current), current,
                                 '/synthetic/songs', at.timestamp(), at)
        self.assertTrue(native.call_args.kwargs['all_directions'])

    def test_direction_version_invalidates_generation_material_not_held_goals(self):
        from taiko_bot.portfolio import policy
        with TemporaryDirectory(dir=os.getenv('QA_RUN_TMPDIR')) as tmp, \
                patch.object(policy, 'read', return_value={}), \
                patch.object(policy, 'player_inputs', return_value={}):
            key = policy.material_key(Path(tmp), 'unit', Path(tmp)/'songs')
            self.assertEqual(key, policy.material_key(Path(tmp), 'unit', Path(tmp)/'songs'))
            with patch.object(policy, 'DIRECTION_VERSION', 'next-direction-policy'):
                self.assertNotEqual(key, policy.material_key(Path(tmp), 'unit', Path(tmp)/'songs'))

    def test_resolves_full_native_pool_before_first_slate_can_consume_the_chart(self):
        # A long mixed chart is both an easy speed candidate and a supported
        # complex exercise. Several higher-ranked complex charts fill M0's
        # weak-axis seats before its speed seat consumes this family.
        ids = [f'song:{i}:course:4' for i in range(1, 7)]
        charts = {cid: chart(cid) for cid in ids}
        index = {cid: structure(cid) for cid in ids}
        axes = profile(speed=-.08, complex=.03, stamina=-.04)
        ranks = dict(speed=[ids[0]], complex=ids[1:4]+[ids[0]], stamina=[])
        rows = {cid: {} for cid in ids}
        for axis, candidates in ranks.items():
            for rank, cid in enumerate(candidates, 1):
                rows[cid][axis] = dict(source='direct', stage='巩固', load=.90 if axis == 'speed' else .92,
                                       reasons=[], rank=rank, evidence='合成连续训练区段')
        old = m0('full', '289aba834e3090373d402277708c24953c410e92817dba450197d270af2c19b9')
        before = old.select(ranks, ['complex'], charts, axes)
        self.assertIn((CID, 'speed'), before)
        self.assertNotIn((CID, 'complex'), before)
        with patch.object(generator, 'evaluate_pool', return_value=(rows, ranks, {})):
            options = generator._specialist(charts, index, (axes, {}, {}, {}), {}, set(), all_directions=True)
        groups = {}
        for option in options:
            groups.setdefault(('deep', option.evidence.details['dimension']), []).append(action_row(charts[option.chart_id], option))
        result = r3_special._fuse(groups, index, axes)
        selected = next(a for a in result if a['chart_id'] == CID)
        self.assertEqual(selected['kind'], 'train_complex')
        self.assertEqual(selected['evidence']['details']['directionChoice']['version'], VERSION)
        self.assertEqual({a['dimension'] for a in selected['evidence']['details']['alternativeGoals']}, {'speed'})
        directory = os.getenv('QA_EVIDENCE_DIR') or self.enterContext(TemporaryDirectory())
        evidence = Path(directory) / 'specialist-direction-m0.json'
        record = dict(case='synthetic-mixed-chart', m0='speed', candidate='complex',
                      admissionUnchanged=True, originalGoalsPreserved=True)
        evidence.write_text(json.dumps(record))
        self.assertEqual(json.loads(evidence.read_text()), record)

    def test_fit_precedes_weakness_and_weakness_breaks_comparable_fit(self):
        groups = {('deep', 'speed'): [action('speed')], ('deep', 'complex'): [action('complex')]}
        axes = profile(speed=.10, complex=-.02)
        winner, = resolve(groups, {CID: structure()}, axes)
        self.assertEqual(winner[3]['kind'], 'train_complex')  # weak speed cannot replace stronger fit
        for weak_axis in ('speed', 'complex'):
            axes = profile(**{weak_axis: .03})
            winner, = resolve(groups, {CID: structure(speed=1.8, complex=1.9)}, axes)
            self.assertEqual(winner[3]['kind'], 'train_'+weak_axis)

    def test_sparse_profile_does_not_invent_a_confirmed_weakness(self):
        groups = {('deep', 'speed'): [action('speed')], ('deep', 'complex'): [action('complex')]}
        axes = dict(speed=dict(coverage=3, relativeDeficit=.4))
        chosen, = resolve(groups, {CID: structure(speed=1.8, complex=2.)}, axes)
        self.assertEqual(chosen[3]['kind'], 'train_complex')
        self.assertFalse(next(s for s in chosen[3]['evidence']['details']['directionChoice']['candidates']
                              if s['dimension'] == 'speed')['weak'])

    def test_structure_band_and_its_explanation_share_the_same_rounding(self):
        groups = {('deep', 'speed'): [action('speed')], ('deep', 'complex'): [action('complex')]}
        winner, = resolve(groups, {CID: structure(speed=1.25-1e-10, complex=1.25)}, profile(speed=.03))
        self.assertEqual(winner[3]['kind'], 'train_speed')
        for score in winner[3]['evidence']['details']['directionChoice']['candidates']:
            self.assertEqual((score['supportBand'], score['supportMargin']), (2, 1.25))

    def test_same_tja_hash_does_not_bind_another_courses_structure(self):
        a = action('complex')
        other_course = structure('song:1:course:5')
        score = assessment('deep', 'complex', 0, a, other_course, profile(complex=.03))
        self.assertIsNone(score['supportMargin'])
        self.assertEqual(score['supportBand'], 0)

    def test_group_order_and_other_charts_never_change_this_charts_direction(self):
        inputs = [(('deep', 'speed'), [action('speed')]),
                  (('v2', 'complex'), [action('complex', source='v2')]),
                  (('v1', 'stamina'), [action('stamina', source='v1')])]
        for items in permutations(inputs):
            groups = dict(deepcopy(items))
            for key, candidates in groups.items():
                # Changing a per-axis rank must only change which chart gets a
                # seat, never which intent wins for the original chart.
                candidates[:0] = [action(key[1], cid=f'song:{10+i}:course:4', source=key[0]) for i in range(5)]
            result = r3_special._fuse(groups, {CID: structure()}, profile(complex=.03))
            selected = next(a for a in result if a['chart_id'] == CID)
            self.assertEqual(selected['kind'], 'train_complex')

    def test_unsupported_or_unbound_structure_cannot_become_strong_evidence(self):
        entry = structure()
        unbound = action('complex', weak=True)
        unbound['evidence']['details']['sourceHash'] = '2'*64
        groups = {('deep', 'complex'): [unbound], ('deep', 'speed'): [action('speed')]}
        winner, = resolve(groups, {CID: entry}, {})
        self.assertEqual(winner[3]['kind'], 'train_speed')
        candidate = next(s for s in winner[3]['evidence']['details']['directionChoice']['candidates']
                         if s['dimension'] == 'complex')
        self.assertIsNone(candidate['supportMargin'])
        entry['stimulus']['dimensions']['speed']['metrics'].pop('longestFastMeasures')
        self.assertIsNone(support('speed', entry))

    def test_rejected_or_overloaded_directions_are_not_resurrected(self):
        bad = action('stamina', weak=True, load=1.09, reasons=['专项负荷超出练习区间'])
        rejected = action('complex', weak=True, reasons=['已拒绝相同方向'])
        groups = {('deep', 'stamina'): [bad], ('deep', 'complex'): [rejected],
                  ('deep', 'speed'): [action('speed')]}
        winner, = resolve(groups, {CID: structure()}, profile(stamina=.5, complex=.4))
        self.assertEqual(winner[3]['kind'], 'train_speed')
        self.assertEqual(len(winner[3]['evidence']['details']['directionChoice']['candidates']), 1)

    def test_v1_processing_does_not_inherit_native_handspeed_weakness(self):
        a = action('high_speed_processing', source='v1')
        score = assessment('v1', 'speed', 0, a, structure(speed=2.), profile(speed=.2))
        self.assertEqual(score['dimension'], 'high_speed_processing')
        self.assertEqual(score['supportBand'], 3)
        self.assertFalse(score['weak'])

    def test_precision_and_burst_have_their_own_support_evidence(self):
        entry = structure()
        entry['burst'] = dict(supported=True, sourceHash=HASH, count=8, bars=6)
        self.assertEqual(support('burst', entry), 2)
        entry['timing'] = dict(sourceHash=HASH, whole=dict(stable=.8, repeat=.9, seconds=60),
                              quarters=[dict(stable=.7)]*4, lastQuarter=dict(stable=.8),
                              lastFourBars=dict(stable=.8), practiceBars=10, patternStability=.4)
        self.assertGreaterEqual(support('accuracy_power', entry), 1.25)
        entry['burst']['sourceHash'] = '2'*64
        self.assertIsNone(support('burst', entry))

    def test_selects_an_original_goal_and_leaves_inputs_immutable(self):
        winner = action('complex', weak=True)
        winner['evidence']['details']['evidenceValidUntil'] = '2027-01-01T00:00:00+00:00'
        loser = action('speed')
        loser['evidence']['details']['evidenceValidUntil'] = '2026-12-01T00:00:00+00:00'
        groups = {('deep', 'speed'): [loser], ('deep', 'complex'): [winner]}
        original = deepcopy(groups)
        selected, = resolve(groups, {CID: structure()}, {})
        result = selected[3]
        for field in ('actionId', 'chart_id', 'kind', 'goal', 'lifecycle', 'target', 'challenge', 'reason'):
            self.assertEqual(result[field], winner[field])
        self.assertEqual(result['evidence']['details']['fit'], winner['evidence']['details']['fit'])
        self.assertEqual(result['evidence']['details']['evidenceValidUntil'], '2027-01-01T00:00:00+00:00')
        self.assertEqual(groups, original)
        json.dumps(result, allow_nan=False)

    def test_no_competing_direction_preserves_m0_chart_choices(self):
        baseline = m0('fusion', '5918f18b0b1cb933e3a8aaba87b0edfb4a477698f84007ea3d393cd3c28e533d')
        groups = {(source, axis): [action(axis, cid=f'song:{100*s+10*d+i}:course:4', source=source)
                                  for i in range(1, 9)]
                  for s, source in enumerate(('deep', 'v2', 'v1'), 1)
                  for d, axis in enumerate(('speed', 'complex', 'stamina'), 1)}
        before = baseline._fuse(deepcopy(groups))
        after = r3_special._fuse(deepcopy(groups))
        self.assertEqual([a['actionId'] for a in after], [a['actionId'] for a in before])

    def test_family_deduplication_runs_after_each_charts_direction_is_fixed(self):
        first = action('complex')
        other = action('speed', cid='song:2:course:4')
        first['family'] = other['family'] = 'shared-family'
        groups = {('deep', 'complex'): [first], ('deep', 'speed'): [other]}
        result = r3_special._fuse(groups, {CID: structure(), other['chart_id']: structure(other['chart_id'])})
        self.assertEqual(len(result), 1)
        self.assertIn(result[0]['actionId'], (first['actionId'], other['actionId']))
