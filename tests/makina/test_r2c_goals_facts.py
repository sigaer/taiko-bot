"""The task page needs an existence verdict, never all matching historical rows."""
from collections import defaultdict
import json
import os
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from experience import World
from taiko_bot.makina.practice_progress import _practice_kinds


class PracticeFacts(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']))
        w = World(folder, empty=True)
        with w.fx.reader.grant(w.fx.actor) as g:
            w.engine.execute(g, now=w.now, validate=g.verify, page_name='任务')
        self.player = w.fx.player
        self.db = sqlite3.connect(w.path)
        self.addCleanup(self.db.close)
        self.chart = 'song:2:course:4'
        self.start = w.now

    def insert(self, count, stamp, current, *, kind='play', interval=False):
        detail = json.dumps(dict(current_observation=current))
        number, = self.db.execute('SELECT COUNT(*) FROM practice_event').fetchone()
        self.db.execute("""WITH RECURSIVE ids(n) AS (SELECT ? UNION ALL SELECT n+1 FROM ids WHERE n<?)
            INSERT INTO practice_event(player,chart,kind,event_key,publication,grade,occurred_at,
                                      interval_start,interval_end,spec,detail,observed_at)
            SELECT ?,?,?,'probe/'||n,'receipt/'||n,'B',?,?,?,'{}',?,? FROM ids""",
            (number+1, number+count, self.player, self.chart, kind, None if interval else stamp,
             stamp if interval else stamp-10, stamp+1, detail, stamp+2))

    def query(self, scopes):
        values = defaultdict(list)
        for scope in scopes:
            values[scope].append(dict(facts=set()))
        _practice_kinds(self.db, self.player, values)
        return [values[key][0]['facts'] for key in scopes]

    def test_many_scopes_match_a_full_read_including_bounds_and_old_nullable_raw_identity(self):
        specs = []
        for n in range(144):
            scope = (self.chart, self.start+n, f'b{n%2}', ('wahlap', 'hiroba')[n%2], [None, 'raw', 'v2'][n%3])
            specs.append(scope)
            self.insert(1, self.start+n, dict(binding=scope[2], source=scope[3], rawChart=scope[4]),
                        kind=('play', 'growth-pb', 'growth-crown', 'growth-flag', 'goal')[n%5], interval=n%2 == 1)
        rows = self.db.execute('SELECT chart,kind,occurred_at,interval_start,detail FROM practice_event '
                               'WHERE player=?', (self.player,)).fetchall()
        expected = []
        for chart, issued, binding, source, raw in specs:
            kinds = set()
            for key, kind, at, lower, detail in rows:
                if kind == 'goal' or key != chart or (at if at is not None else lower) <= issued:
                    continue
                current = json.loads(detail)['current_observation']
                if (current['binding'], current['source'], current.get('rawChart')) == (binding, source, raw):
                    kinds.add(kind)
            expected.append(kinds)
        self.assertEqual(self.query(specs), expected)
        self.assertFalse(expected[-1])
        self.assertEqual(self.query([(self.chart, self.start, 'different', 'wahlap', None)]), [set()])

    def test_same_chart_repeated_practice_does_not_materialize_or_scan_all_dates(self):
        scope = (self.chart, self.start, 'scope', 'wahlap', self.chart)
        current = dict(binding=scope[2], source=scope[3], rawChart=scope[4])

        def work():
            calls = []

            def tick():
                calls.append(1)
                return 0

            self.db.set_progress_handler(tick, 25)
            try:
                self.assertEqual(self.query([scope]), [{'play'}])
            finally:
                self.db.set_progress_handler(None, 0)
            return len(calls)

        self.insert(1, self.start+10, current)
        first = work()
        self.insert(8192, self.start+30, current)
        self.assertLess(work(), first * 3)
        # A delayed observation time alone cannot move this play after delivery.
        self.assertEqual(self.query([(self.chart, self.start+30, *scope[2:])]), [set()])
