"""Check the bounded history reads against an independent, unbounded reference."""
from collections import defaultdict
import os
from pathlib import Path
from random import Random
import sqlite3
import tempfile
import unittest

from taiko_bot.makina import shared_experience_query as history


class ReadBounds(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']))
        self.db = sqlite3.connect(Path(folder) / 'history.sqlite')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE practice_event (
                id INTEGER PRIMARY KEY, player TEXT, chart TEXT, publication TEXT, kind TEXT,
                observed_at INTEGER, occurred_at INTEGER, interval_end INTEGER,
                event_key TEXT NOT NULL, UNIQUE(player,event_key)
            );
            CREATE INDEX history ON practice_event(player,chart,kind,id);
            CREATE TABLE makina_visit_event (player TEXT, event_key TEXT);
        """)

    def test_partial_cursor_ties_and_seen_before_limit(self):
        rng = Random(2193)
        heads, owner, seen = {}, {}, set()
        for i in range(1, 2001):
            player = 'a' if i % 7 else 'b'
            chart, publication = f'song:{rng.randrange(3)}', f'pub:{i // 14}'
            kind = ('goal', 'play', 'growth-pb', 'play')[i % 4]
            observed, occurred, upper = i // 36, i // 19 if i % 3 else None, i // 7 if i % 5 else None
            self.db.execute('INSERT INTO practice_event VALUES(?,?,?,?,?,?,?,?,?)',
                            (i, player, chart, publication, kind, observed, occurred, upper, f'fact/{i}'))
            if player == 'a':
                owner[i] = chart, publication
                clock = occurred if occurred is not None else upper if upper is not None else observed
                heads[chart, publication] = (observed, kind != 'play', clock, i)
            if i % 5 < 3:
                seen.add(i)
                self.db.execute("INSERT INTO makina_visit_event VALUES('a',?)", (f'anchor/{i}',))
            else:
                self.db.execute("INSERT INTO makina_visit_event VALUES('b',?)", (f'anchor/{i}',))
        for before in (None, 2001, 1999, 1988, 991, 245, 5, 1):
            earlier = sorted((i for i in owner if before is None or i < before), reverse=True)
            for limit in (1, 2, 5, 12, 47):
                page = set(earlier[:12 * limit])
                for unseen in (False, True):
                    with self.subTest(before=before, limit=limit, unseen=unseen):
                        ranks = [r for r in heads.values() if r[-1] in page and (not unseen or r[-1] not in seen)]
                        ranks.sort(key=lambda r: r if unseen else r[-1], reverse=True)
                        expected = [(*owner[r[-1]], r[-1]) for r in ranks[:limit]]
                        self.assertEqual(list(history._anchors(self.db, 'a', limit, before, unseen)), expected)

    def test_batch_budget_fallback_and_scattered_chart_watermarks(self):
        probes = (('play', 'DESC', 12), ('play', 'ASC', 1), ('growth-pb', 'DESC', 12))
        for n in (1, 5, 6, 25, 128, 129):
            for extra in (-1, 0, 1, 200):
                # The maximum cursor covers all of the probe; most individual
                # charts end earlier. One heavily played chart can fill the probe.
                total = n * 25 + extra
                charts = {f'song:{i}': (total if i == 0 else i * 19) for i in range(n)}
                records = defaultdict(list)
                self.db.execute('DELETE FROM practice_event')
                for i in range(1, total + 1):
                    chart = f'song:{i % n}' if i <= n * 20 else 'song:0'
                    kind = 'play' if i // n % 4 else 'growth-pb'
                    self.db.execute("INSERT INTO practice_event(id,player,chart,kind,event_key) VALUES(?,'a',?,?,?)",
                                    (i, chart, kind, f'fact/{i}'))
                    if i <= charts[chart]:
                        records[chart, kind].append(i)
                self.db.executemany('INSERT INTO practice_event(id,player,chart,kind,event_key) VALUES(?1,?2,?3,?4,?1)',
                                    [(-1, 'b', 'song:0', 'play'), (-2, 'a', 'song:0', 'goal'),
                                     (-3, 'a', 'another', 'growth-pb'), (total + 1, 'a', 'song:0', 'play')])
                expected = set()
                for (chart, kind), ids in records.items():
                    expected.update(ids[-12:])
                    if kind == 'play':
                        expected.add(ids[0])
                with self.subTest(charts=n, extra=extra):
                    probe = history._batch_ids(self.db, 'a', charts, probes)
                    self.assertEqual(probe, expected if 6 <= n <= 128 and extra <= 0 else None)
                    actual = {row[0] for query, args in history._history(self.db, 'a', charts, probes, 'id')
                              for row in self.db.execute(query, args)}
                    self.assertEqual(actual, expected)

    def test_retired_play_cannot_hide_the_true_latest_or_first_even_at_limit_one(self):
        rows = [(i, 'a', 'song:1', f'p{i}', 'play', f'fact/{i}') for i in range(1, 20)]
        rows.extend((i + 20, 'a', 'song:1', f'p{i}', 'correction', f'revision/{i}')
                    for i in range(1, 20) if i != 2)
        rows.append((41, 'b', 'song:1', 'p2', 'correction', 'revision/2'))
        self.db.executemany('INSERT INTO practice_event(id,player,chart,publication,kind,event_key) '
                            'VALUES(?,?,?,?,?,?)', rows)
        self.assertEqual(list(history._anchors(self.db, 'a', 1, None, False)), [('song:1', 'p2', 2)])
        for count in (1, 6):
            charts = {f'song:{i}': 41 for i in range(1, count + 1)}
            probes = (('play', 'DESC', 1), ('play', 'ASC', 1))
            actual = {row[0] for query, args in history._history(self.db, 'a', charts, probes, 'id')
                      for row in self.db.execute(query, args)}
            self.assertEqual(actual, {2})
