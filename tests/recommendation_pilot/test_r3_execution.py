"""Safety checks for R3 scheduling and the two request-local indexes."""
from itertools import product
from random import Random
import unittest
from unittest.mock import patch

from taiko_bot.portfolio import pg_cohort, score_parallel
from taiko_bot.portfolio.r3_facts import ICONS
from taiko_bot.portfolio.specialist_similar import structure_distance
from taiko_bot.portfolio.structure_index import StructureIndex
from taiko_bot.recommendation_pilot.local_cohort_r172 import LocalCohortIndex


class CurrentScores(unittest.TestCase):
    def test_achievement_missing_counters_and_source_conflicts(self):
        for source, icon, plays, counts in product(
                ('wahlap', 'hiroba'), (None, *ICONS), (None, 0, 1), product((None, 0, 1), repeat=3)):
            rank = ICONS.get(icon) if source == 'hiroba' else None
            earned = max((i for i, n in enumerate(counts, 1) if n and n > 0), default=0)
            expected = None
            if (plays or rank is not None) and (rank is None or rank >= earned):
                highest = earned if rank is None else rank
                expected = tuple(True if highest >= i else False if rank is not None or n is not None else None
                                 for i, n in enumerate(counts, 1))
            self.assertEqual(pg_cohort._achievement(source, plays, *counts, icon), expected)

    def test_all_deduplicated_peers_retain_weights_and_quartiles(self):
        ratings = {i: 8.1 + .125 * i for i in range(15)}
        facts, players = {}, []
        for i, rating in ratings.items():
            rows = []
            for chart in ((1, 4), (1, 5), (2, 4)):
                score = (0, None, 975000, 975000, 999500)[(i + chart[1]) % 5]
                facts[i, chart] = (score, True, None, False)
                rows.append(dict(canonicalChartId=pg_cohort._identity(*chart), score=score))
            players.append(dict(accountId=str(i), rating=rating, charts=rows))
        expected = LocalCohortIndex(players).conditioned_scores(owner_id='owner', rating_center=9.)
        self.assertEqual(pg_cohort._conditioned(facts, ratings, 9.), expected)


class StructureBounds(unittest.TestCase):
    def test_every_scalar_match_survives_in_input_order_including_boundaries(self):
        rng = Random(91)

        def entry(f):
            return dict(stars=8 + int(f), timing=dict(
                whole=dict(median2sHz=2.5*f, peak4sHz=3*f, stable=.20*f),
                lastQuarter=dict(stable=.25*f), colorChangesPer100=20*f,
                subdivisions={'24': .09*f}, patternStability=0.3))

        structures = {i: entry(rng.random() * 2) for i in range(80)}
        structures.update({80: entry(0), 81: entry(1), 82: entry(1.0000001)})
        index = StructureIndex(structures, structures)
        for cid, target in structures.items():
            expected = [i for i, other in structures.items()
                        if structure_distance(target, other, 'accuracy_power')[0] <= 1]
            self.assertEqual(index.candidates(cid), expected)
        self.assertIn(81, index.candidates(80))
        self.assertNotIn(82, index.candidates(80))
        structures[83] = {}
        self.assertEqual(index.candidates(83), list(range(83)))


class Scheduling(unittest.TestCase):
    def test_parent_runs_once_on_serial_retry_and_its_errors_are_not_swallowed(self):
        calls = []

        def failed_child(contexts, compute, timeout, workers, costs, parent):
            parent()
            raise ChildProcessError()

        with patch.object(score_parallel, '_can_fork', return_value=True), \
                patch.object(score_parallel, 'worker_count', return_value=2), \
                patch.object(score_parallel, '_parallel', side_effect=failed_child):
            with self.assertLogs(score_parallel.LOG, level='WARNING'):
                result = score_parallel.score_splits(['b', 'a'], lambda k: {k: k}, prepare=lambda: calls.append(1))
            self.assertEqual(list(result), ['b', 'a'])
            self.assertEqual(calls, [1])

            def failed_parent():
                calls.append(2)
                raise ValueError('unavailable evidence')

            with self.assertRaisesRegex(ValueError, 'unavailable evidence'):
                score_parallel.score_splits(['b', 'a'], lambda k: {k: k}, prepare=failed_parent)
            self.assertEqual(calls, [1, 2])

    def test_weighted_jobs_preserve_all_splits_including_empty_folds(self):
        costs = dict(a=1, b=0, c=3, d=4, e=2)
        assigned = score_parallel._assign(list(costs), 2, costs)
        self.assertCountEqual([k for job in assigned for k in job], list(costs))
        self.assertLessEqual(max(sum(costs[k] for k in job) for job in assigned), 5)
