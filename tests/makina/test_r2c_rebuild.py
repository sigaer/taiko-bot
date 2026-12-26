"""A partial progress restore must not re-award or suppress a title or grade."""
import json
import unittest
from unittest.mock import patch

from experience import iso
import test_r2c_equivalence as support
from taiko_bot.makina import achievements, progress_buckets, progress_index
from taiko_bot.makina.release_calendar import ANCHOR, WEEK

ACCOUNT = "kind='account' AND name='progress'"
TITLE = "SELECT COUNT(*) FROM inventory_entitlement WHERE item_id='score_recorder'"


def _check(c):
    with c.w.engine.ledger.snapshot() as tx:
        args = tx, c.w.fx.player, c.w.engine.rules
        c.assertTrue(progress_index.audit(*args, deep=True))
        return achievements.progress(*args)[0]


def _legacy(c):
    """One fully verified old mission without a corresponding continuous receipt."""
    w = c.w
    with w.engine.ledger.transaction() as tx:
        spec = json.dumps(dict(category='score_growth', chart=support.CHART))
        tx.execute("INSERT INTO mission(player,week,spec,status,pending_evidence) VALUES(?,?,?,'completed',0)",
                   (w.fx.player, ANCHOR, spec))
        mission = tx.execute('SELECT id FROM mission WHERE player=?', (w.fx.player,)).fetchone()[0]
        tx.execute("""INSERT INTO evidence_event(player,week,mission_id,publication,reference,grade,
                   achieved,reason,occurred_at,observed_at,rule_version)
                   VALUES(?,?,?,'older','old/1','A',1,'',?,?,'v1')""",
                   (w.fx.player, ANCHOR, mission, iso(w.now - 10), w.now))


def chart_threshold(cases, source, mode):
    c = cases.opened(source, rows=12)
    w = c.w
    if mode == 'legacy':
        _legacy(c)
    c.sync(*range(2 if mode == 'legacy' else 1, 9), high_score=880000)
    c.ask()
    older = c.scalar("SELECT value FROM makina_progress WHERE " + ACCOUNT)
    c.sync(9, high_score=880000)
    c.ask()
    c.assertEqual(_check(c)['score'], 9)
    with w.engine.ledger.transaction() as tx:
        if mode == 'stale':
            # A genuine, older account row against already updated chart rows.
            tx.execute("UPDATE makina_progress SET value=? WHERE " + ACCOUNT, (older,))
        elif mode == 'partial':
            value = json.loads(tx.execute("SELECT value FROM makina_progress WHERE kind='chart' AND name=?",
                                          (support.CHART,)).fetchone()[0])
            value['kinds'].remove('score_growth')
            tx.execute("UPDATE makina_progress SET value=? WHERE kind='chart' AND name=?",
                       (json.dumps(value), support.CHART))
        else:
            tx.execute("DELETE FROM makina_progress WHERE kind='chart' AND name=?", (support.CHART,))
        c.assertFalse(progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True))

    c.sync(1, high_score=890000)
    c.ask()
    c.assertEqual(_check(c)['score'], 9)
    c.assertEqual(c.scalar(TITLE), 0)
    c.sync(10, high_score=890000)
    # A repaired cursor must not keep replaying the whole account.
    with patch.object(progress_index, '_seed_legacy', side_effect=AssertionError('unnecessary full rebuild')):
        c.ask()
        c.ask()
    c.assertEqual(_check(c)['score'], 10)
    c.assertEqual(c.scalar(TITLE), 1)
    before = cases.credited(c)
    c.sync(10, high_score=891000)
    c.ask()
    c.assertEqual(cases.credited(c), before)
    c.assertEqual(_check(c)['score'], 10)
    c.assertEqual(c.scalar(TITLE), 1)


def weekly_tiers(cases, source):
    c = cases.opened(source, rows=12)
    w = c.w
    c.sync(*range(1, 11))
    c.ask()
    c.assertEqual(_check(c)['high_growth_week'], 1)
    with w.engine.ledger.transaction() as tx:
        tx.execute("DELETE FROM makina_progress WHERE kind='week' AND name=?", (str(ANCHOR),))
    c.sync(11, 12)
    received = cases.credited(c)
    seen = c.sql('SELECT * FROM makina_progress ORDER BY kind,name')
    save = progress_buckets.Buckets.save

    def interrupt(groups, statement):
        c.assertIsNone(groups.previous)  # We are inside a full repair.
        save(groups, statement)
        raise RuntimeError('after rebuilding weekly buckets')

    with w.fx.reader.grant(w.fx.actor) as grant, patch.object(progress_buckets.Buckets, 'save', interrupt):
        with c.assertRaisesRegex(RuntimeError, 'after rebuilding weekly buckets'):
            w.engine.execute(grant, now=w.now, validate=grant.verify)
    c.assertEqual(c.sql('SELECT * FROM makina_progress ORDER BY kind,name'), seen)
    c.assertEqual(cases.credited(c), received)
    c.assertEqual(c.scalar("SELECT COUNT(slot) FROM weekly_reward_opportunity"), 10)
    c.ask()
    c.assertEqual(_check(c)['high_growth_week'], 1)
    c.assertEqual(c.sql("SELECT SUM(exp),SUM(sand) FROM reward WHERE kind='WeeklyTier'"), [(100, 80)])
    c.assertEqual(c.scalar("SELECT COUNT(slot) FROM weekly_reward_opportunity"), 12)


def dropped_watch(cases, source):
    c = cases.opened(source, support.score(1))
    w = c.w
    c.sync(1, high_score=910000, best_score_rank=5)
    c.ask()
    state = json.loads(c.scalar('SELECT value FROM makina_progress WHERE ' + ACCOUNT))
    c.assertTrue(state['watch'])
    state['watch'] = {}
    with w.engine.ledger.transaction() as tx:
        tx.execute('UPDATE makina_progress SET value=? WHERE ' + ACCOUNT, (json.dumps(state),))
    c.sync(1, high_score=955000, best_score_rank=6)
    c.ask()
    c.assertEqual(c.sql("SELECT exp FROM reward WHERE kind='GoalReward' ORDER BY id"), [(6,), (4,)])
    c.assertEqual(_check(c)['gold_pass'], 1)


def missing_gold(cases, source):
    c = cases.opened(source, support.score(1), support.crown(1))
    w = c.w
    c.sync(1, high_score=955000, best_score_rank=6)
    c.ask()
    # One target is gold. A different, open crown goal on this chart
    # continues to observe practice across a missing Publication.
    c.sync(seconds=WEEK)
    c.sync(1, high_score=968000, best_score_rank=6)
    with cases.interrupt(w):
        c.ask()
        c.assertEqual(c.scalar("SELECT COUNT(*) FROM practice_evidence_gap"), 1)
    with w.engine.ledger.transaction() as tx:
        c.assertEqual(tx.execute("DELETE FROM makina_progress WHERE kind='gold'").rowcount, 1)
        c.assertFalse(progress_index.audit(tx, w.fx.player, w.engine.rules, deep=True))
    c.sync(1, high_score=980000, best_score_rank=7)
    c.ask()
    c.assertEqual(cases.facts(c), [(support.CHART, 'goal', ANCHOR, True)])
    c.assertEqual(c.sql("SELECT week,exp,sand FROM reward WHERE kind='GoalReward'"), [(ANCHOR, 10, 10)])
    c.assertEqual(c.scalar("SELECT COUNT(*) FROM practice_evidence_gap"), 0)

    # Explicit, reversible maintenance fixes all buckets and the visible
    # counts, without advancing the live cursor or minting entitlements.
    tables = (('reward', 'id'), ('weekly_reward_opportunity', 'week,chart'), ('achievement_unlock', 'achievement_id'),
              ('inventory_entitlement', 'item_id'), ('growth_memory', 'kind'))
    assets = {q: c.sql(q) for q in (f'SELECT * FROM {table} ORDER BY {key}' for table, key in tables)}
    cursor = c.sql('SELECT * FROM practice_sync_cursor')
    with w.engine.ledger.transaction() as tx:
        args = tx, w.fx.player, w.engine.rules
        # Audit the missing row and the incorrect summary independently.
        progress_index.update(*args, rebuild=True)
        c.assertTrue(progress_index.audit(*args, deep=True))
        tx.execute("UPDATE practice_sync_cursor SET counts='{}'")
        c.assertFalse(progress_index.audit(*args, deep=True))
        c.assertEqual(progress_index.update(*args, rebuild=True), achievements.progress(*args))
        c.assertTrue(progress_index.audit(*args, deep=True))
    c.assertEqual(c.sql('SELECT * FROM practice_sync_cursor'), cursor)
    for query, rows in assets.items():
        c.assertEqual(c.sql(query), rows)
    cases.repeat(c, cases.credited(c))


def batch_integrity(cases):
    c = cases.opened('wahlap')
    ledger, player = c.w.engine.ledger, c.w.fx.player
    names = [f'song:{n}:course:4' for n in range(1000, 1301)]
    query = 'SELECT * FROM makina_progress ORDER BY kind,name'
    before = c.sql(query)
    batches = []

    def upsert(n):
        batches.append(n)
        return progress_index._upsert(n)

    def populate(tx):
        groups = progress_buckets.Buckets(tx, player, None)
        groups('chart', 'empty')
        for value, name in enumerate(names):
            groups('chart', name)['plays'] = value
        return groups

    def interrupt(n):
        if len(batches) == 2:
            raise RuntimeError('last batch')
        return upsert(n)

    with c.assertRaisesRegex(RuntimeError, 'last batch'), ledger.transaction() as tx:
        populate(tx).save(interrupt)
    c.assertEqual(batches, [150, 150])
    c.assertEqual(c.sql(query), before)
    batches.clear()
    with ledger.transaction() as tx:
        populate(tx).save(upsert)
        c.assertEqual(batches, [150, 150, 1])
        groups = progress_buckets.Buckets(tx, player, {})
        groups.load('chart', names)
        c.assertEqual([groups('chart', name)['plays'] for name in names], list(range(301)))
        groups('chart', names[150])['plays'] += 8
        groups.save(upsert)
        c.assertEqual(batches, [150, 150, 1, 1])
    c.assertEqual(len(c.sql(query)), len(before) + 301)
    raw = c.scalar("SELECT value FROM makina_progress WHERE kind='chart' AND name=?", names[150])
    c.assertEqual(progress_buckets.unpack(player, 'chart', names[150], raw), {'plays': 158})


class Rebuild(unittest.TestCase):
    def setUp(self):
        self.cases = support.EqualEvidence()
        self.addCleanup(self.cases.doCleanups)

    def test_batched_rebuild_rollback_and_deltas(self):
        batch_integrity(self.cases)

    def test_nine_distinct_charts_cannot_earn_the_tenth_title(self):
        for mode in ('dropped', 'partial', 'legacy', 'stale'):
            with self.subTest(mode=mode):
                chart_threshold(self.cases, 'wahlap', mode)

    def test_a_missing_week_does_not_double_count_tiers_four_and_five(self):
        weekly_tiers(self.cases, 'wahlap')

    def test_damaged_watches_do_not_suppress_the_first_real_upgrade(self):
        dropped_watch(self.cases, 'wahlap')

    def test_a_recovered_favorite_does_not_earn_the_same_gold_twice(self):
        for source in ('wahlap', 'hiroba'):
            with self.subTest(source=source):
                missing_gold(self.cases, source)
