"""R2 ACK-only cohorts on synthetic timelines and the existing practice engine."""
import asyncio
from contextlib import redirect_stdout
from datetime import datetime
from functools import partial
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from experience import World, iso
from scripts.makina.visit_metrics import DAY, Sample, Visit, Window, report
from scripts.makina.visit_metrics_qa import example, main, read_qa
from taiko_bot.makina.reward_weeks import SHANGHAI, WEEK, week_start
from taiko_bot.makina.service import handle_text, settle_for_sheet, sync_sheet_delivery
from taiko_bot.makina.visits import held_sheet, platform_key

START = int(datetime(2026, 12, 21, tzinfo=SHANGHAI).timestamp())


def cohort(*visits, since=START, until=START + 13 * WEEK, **overrides):
    values = dict(visits=visits, sheets=(), plays=(), purchases=(), created={}, prior_weeks={})
    values.update(overrides)
    return report(Sample(**values), Window(START, since, until))


class WindowTests(unittest.TestCase):
    def test_example_anonymous_owners_held_sheet_and_returning_vs_continuous(self):
        data = example()
        self.assertEqual(data['active_accounts'], 2)
        self.assertEqual(data['unchanged_share'], dict(eligible=5, hits=2, rate=.4))
        for name, numerator, denominator in (
                ('recommendation_access', 1, 2), ('practice_return_7d', 1, 2),
                ('w4', 2, 2), ('continuous_w4', 1, 2), ('w12', 1, 2), ('continuous_w12', 1, 2),
                ('memory_revisit_28d', 1, 1), ('equipped_14d', 1, 1), ('unchanged_engagement', 1, 1)):
            metric = data['metrics'][name]
            self.assertEqual((metric['hits'], metric['eligible']), (numerator, denominator), name)
        self.assertIsNone(data['letter_to_list'])
        self.assertIsNone(data['letter_to_play'])
        self.assertEqual(set(data['baseline']), {'one_week', 'four_weeks', 'new_profile'})
        self.assertNotIn('first_explorer', json.dumps(data))

    def test_partial_week_incomplete_follow_up_and_missing_sources_are_not_zero(self):
        with self.assertRaises(ValueError):
            Window(START - 1, START, START + WEEK)
        v = Visit('p', START, 1, '主页')
        self.assertIsNone(cohort(v, until=START + WEEK - 1)['metrics'])
        self.assertIsNone(cohort(v, since=START + 1)['metrics'])
        self.assertIsNone(cohort(visits=None)['metrics'])
        data = cohort(v, sheets=None, plays=None, purchases=None)['metrics']
        for name in ('recommendation_access', 'practice_return_7d', 'equipped_14d'):
            self.assertIsNone(data[name])
        for n in (4, 12):
            end = START + (n + 1) * WEEK
            visits = (v, Visit('p', end - 2, 2, '回忆'))
            incomplete = cohort(*visits, until=end - 1)['metrics'][f'w{n}']
            self.assertEqual(incomplete, dict(hits=0, eligible=0, pending=1, rate=None))
            self.assertEqual(cohort(*visits, until=end)['metrics'][f'w{n}']['rate'], 1)

    def test_reliable_first_since_rollout_prior_visit_and_gap(self):
        data = cohort(Visit('p', START - 29 * DAY, 1, '成长'), Visit('p', START, 2, '回忆'),
                      Visit('p', START + 4 * WEEK, 3, '任务'), since=START - 6 * WEEK)
        self.assertEqual(data['returning_accounts'], 1)
        self.assertEqual(data['metrics']['w4']['eligible'], 0)
        self.assertEqual(data['first_observed_accounts'], 0)
        interrupted = cohort(Visit('p', START - 29 * DAY, 1, '成长'),
                             Visit('p', START - DAY, 2, '主页', kind='unidentified'),
                             Visit('p', START, 3, '回忆'), since=START - 6 * WEEK)
        self.assertEqual(interrupted['returning_accounts'], 0)
        self.assertEqual(interrupted['first_observed_accounts'], 0)

    def test_exact_play_only_qualifying_page_after_play_through_day_seven(self):
        t = START + DAY
        plays = tuple((str(i), t) for i in range(6))
        visits = [Visit(str(i), t + dt, i, page) for i, (dt, page) in enumerate((
            (0, '共同成长'), (WEEK, '适用目标'), (WEEK + 1, '回忆'), (1, '商店'),
            (1, '回忆详情'), (3, '历史练习')))]
        visits.append(Visit('1', t + 6, 7, '任务'))
        observed = cohort(*visits, plays=plays, until=t + WEEK)['metrics']['practice_return_7d']
        self.assertEqual(observed, dict(hits=0, eligible=0, rate=None, pending=6))
        mature = cohort(*visits, plays=plays + (('1', t + 10),), until=t + WEEK + 1)
        self.assertEqual(mature['metrics']['practice_return_7d'],
                         dict(hits=2, eligible=6, rate=.333333, pending=0))

    def test_growth_history_counts_as_a_return_but_shop_and_chat_do_not(self):
        pages = ('历史', '主页', '商店', '聊聊', '回忆详情')
        visits = [Visit(str(i), START + 1, i, page) for i, page in enumerate(pages)]
        data = cohort(*visits, plays=tuple((v.player, START) for v in visits))
        self.assertEqual(data['active_accounts'], 5)
        self.assertEqual(data['metrics']['practice_return_7d']['hits'], 1)

    def test_memory_requires_first_view_same_account_same_subject_and_next_local_day(self):
        t = START + DAY - 2
        visits = [Visit(str(i), t, i, '回忆详情', 'first') for i in range(4)]
        for i, (delay, subject) in enumerate(((1, 'first'), (2, 'first'), (28*DAY, 'first'), (28*DAY+1, 'first'))):
            visits.append(Visit(str(i), t + delay, 4 + i, '回忆详情', subject))
        visits.extend((Visit('0', t + 3, 10, '回忆详情', 'other'),
                       Visit('x', t, 11, '回忆详情'), Visit('y', t + 2, 12, '回忆')))
        metric = cohort(*visits)['metrics']['memory_revisit_28d']
        self.assertEqual(metric, dict(hits=2, eligible=4, rate=.5, pending=0))
        earlier = Visit('1', START - DAY, 13, '回忆详情', 'first')
        self.assertEqual(cohort(*visits, earlier, since=START - WEEK)['metrics']['memory_revisit_28d']['hits'], 1)

    def test_equipped_same_item_within_fourteen_days(self):
        t = START + DAY
        paid = tuple((str(i), t, 'first_explorer') for i in range(4))
        visits = [Visit(str(i), t + dt, i, page, subject) for i, (dt, page, subject) in enumerate((
            (14*DAY, '装备', 'first_explorer'), (1, '试戴', 'first_explorer'),
            (1, '装备', 'other'), (14*DAY + 1, '装备', 'first_explorer')))]
        self.assertEqual(cohort(*visits, purchases=paid)['metrics']['equipped_14d']['hits'], 1)
        self.assertEqual(cohort(*visits, purchases=paid, until=t + 14*DAY)['metrics']['equipped_14d']['pending'], 4)

    def test_same_second_has_stable_order_unknown_never_compares_and_accounts_stay_separate(self):
        visits = [
            Visit('p', START, 2, '回忆详情', 'x', 'known', copy_id='greet'),
            Visit('p', START, 1, '回忆详情', 'x', 'known', copy_id='greet'),
            Visit('p', START, 3, '回忆详情', 'x', 'known', kind='unidentified'),
            Visit('p', START, 4, '成长', score_key='known', copy_id='greet'),
            Visit('p', START, 5, '成长'), Visit('p', START, 6, '成长'),
            Visit('other', START, 7, '回忆详情', 'x', 'known'),
            Visit('other', START, 8, '推荐歌曲', kind='held_sheet')]
        data = cohort(*visits)
        self.assertEqual(data['unchanged_share'], dict(hits=1, eligible=6, rate=.166667))
        self.assertEqual(data['unconfirmed_visits'], 5)
        self.assertEqual(data['coverage']['unidentified_rows'], 1)
        self.assertEqual(data['consecutive_copy_repeat'], dict(hits=1, eligible=1, rate=1.))
        self.assertEqual(data['metrics']['unchanged_engagement']['hits'], 1)

    def test_aggregate_is_bounded_independent_of_players_requests_and_subjects(self):
        rows = [Visit(f'private-account-{i}', START, i, '回忆详情', f'private-key-{i}') for i in range(2500)]
        data = cohort(*rows)
        self.assertEqual(data['active_accounts'], len(rows))
        encoded = json.dumps(data)
        self.assertNotIn('private-', encoded)
        self.assertLess(len(encoded), len(json.dumps(cohort(rows[0]))) + 200)


class HistoryTests(unittest.TestCase):
    def test_an_unidentified_earlier_visit_is_not_a_first_visit_or_a_first_memory(self):
        visits = (Visit('p', START - DAY, 1, '回忆详情', 'x', kind='unidentified'),
                  Visit('p', START, 2, '回忆详情', 'x'), Visit('p', START + DAY, 3, '回忆详情', 'x'),
                  Visit('p', START + 4 * WEEK, 4, '主页'), Visit('q', START, 5, '回忆详情', 'x'))
        data = cohort(*visits, since=START - WEEK)
        self.assertEqual(data['first_observed_accounts'], 1)
        self.assertEqual(data['metrics']['w4'], dict(hits=0, eligible=1, rate=0., pending=0))
        self.assertEqual(data['metrics']['memory_revisit_28d'], dict(hits=0, eligible=1, rate=0., pending=0))

    def test_an_unidentified_reply_in_the_first_week_keeps_the_account_in_that_cohort(self):
        data = cohort(Visit('p', START, 1, '主页', kind='unidentified'), Visit('p', START + 1, 2, '主页'))
        self.assertEqual(data['first_observed_accounts'], 1)

    def test_a_short_history_is_reported_next_to_the_frequency_bands(self):
        visits = [Visit(p, START, n, '主页') for n, p in enumerate('abcd')]
        data = cohort(*visits, prior_weeks=dict(a=1, b=1, c=4), created=dict(
            a=START - 5 * WEEK, b=START - WEEK, c=START - 4 * WEEK + 1, d=START - WEEK))
        self.assertEqual(data['baseline']['one_week']['w4']['eligible'], 2)
        self.assertEqual(data['coverage']['short_history_accounts'], 1)


class SecondRoundTests(unittest.TestCase):
    def test_personal_memory_cards_and_new_growth_pages(self):
        t = START + DAY
        pages = (('回忆卡', 'memory/3'), ('回忆卡', ''), ('个人回忆', ''), ('回信', 'week/1'), ('回信', ''),
                 ('月报', 'month/1'), ('清单', 'list'), ('季度', 's'), ('周年', 'y'), ('成长对照', ''), ('衣橱', ''))
        visits = [Visit(str(i), t + 1, i, page, subject) for i, (page, subject) in enumerate(pages)]
        data = cohort(*visits, Visit('0', t + 2 * DAY, 20, '回忆卡', 'memory/3'),
                      Visit('1', t + 2 * DAY, 21, '回忆卡', 'memory/3'),
                      plays=tuple((v.player, t) for v in visits))['metrics']
        # Cards that do not exist and letters that were not written are no return to a growth page. Player 1 came back later.
        self.assertEqual(data['practice_return_7d']['hits'], 9)
        self.assertEqual(data['memory_revisit_28d'], dict(hits=1, eligible=2, rate=.5, pending=0))

    def test_editing_the_list_with_unchanged_scores_counts_but_looking_at_it_does_not(self):
        visits = [v for n, subject in enumerate(('add/7', 'edit', 'list', ''))
                  for v in (Visit(str(n), START, n, '主页', score_key='k'),
                            Visit(str(n), START + 1, 10 + n, '清单', subject, 'k'))]
        self.assertEqual(cohort(*visits)['metrics']['unchanged_engagement'],
                         dict(hits=2, eligible=4, rate=.5, pending=0))

    def letters(self, *extra, plays=(), until=START + 13 * WEEK, letters=None):
        opened = [Visit(p, START + DAY, n, '回信', 'week/9') for n, p in enumerate('abcde')]
        letters = {(p, 'week/9'): ((7, 'song'), (8, 'other')) for p in 'abcd'} if letters is None else letters
        return cohort(*opened, *extra, letters=letters, letter_plays=plays, until=until)

    def test_letter_conversion_needs_its_own_candidate_after_the_first_open(self):
        t = START + DAY
        extra = (Visit('a', t + 7 * DAY, 10, '清单', 'add/5/7'), Visit('b', t + 1, 11, '清单', 'add/70'),
                 Visit('c', t - 1, 12, '清单', 'add/7'), Visit('d', t + 7 * DAY + 1, 13, '清单', 'add/8'),
                 Visit('e', t + 1, 14, '清单', 'add/7'))
        plays = (('a', t + 14 * DAY, 'other'), ('b', t, 'song'), ('c', t + 1, 'unrelated'), ('d', t + 14 * DAY + 1, 'song'))
        data = self.letters(*extra, plays=plays)
        self.assertEqual(data['letter_to_list'], dict(hits=1, eligible=4, rate=.25, pending=0))
        self.assertEqual(data['letter_to_play'], dict(hits=1, eligible=4, rate=.25, pending=0))
        early = self.letters(*extra, plays=plays, until=t + 7 * DAY + 1)
        self.assertEqual((early['letter_to_list']['eligible'], early['letter_to_play']['pending']), (4, 4))

    def test_letter_opened_last_week_belongs_to_that_week_and_missing_sources_stay_unknown(self):
        earlier = Visit('a', START - DAY, 0, '回信', 'week/9')
        opened = Visit('a', START, 1, '回信', 'week/9')
        data = cohort(earlier, opened, since=START - WEEK, letters={('a', 'week/9'): ((7, 'song'),)}, letter_plays=())
        self.assertEqual(data['letter_to_list']['eligible'], 0)
        self.assertIsNone(cohort(opened, letter_plays=())['letter_to_list'])
        self.assertIsNone(cohort(opened, letters={}, plays=None)['letter_to_play'])


class RealLedger(unittest.TestCase):
    def world(self, **options):
        temp = TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        w = self.w = World(temp.name, **options)
        self.week = week_start(w.now)
        self.owner = w.fx.reader, w.fx.actor, w.fx.player, w.engine
        sync_sheet_delivery(*self.owner, w.now)
        return w

    def measure(self, *, week=None, since=None, until=None):
        window = Window(week or self.week, since or self.week, until or self.week + 13 * WEEK)
        return read_qa(self.w.fx.root, window)

    def request(self, command, key, *, ack=True):
        w = self.w
        replies = []

        async def send(text, verify, *, controls):
            verify()
            replies.append(text)
            return ack

        asyncio.run(handle_text(w.fx.actor, 'makina ' + command, w.fx.reader, w.engine, send,
                                request_key=key, clock=lambda: w.now))
        return ''.join(replies)

    def test_same_qq_different_selected_account_same_week_and_retry(self):
        w = self.world()
        fx = w.fx
        # The original account received a sheet. Viewing growth on a different
        # selected account must not count as a return by the first player.
        first, original = fx.player, fx.state.records
        fx.player = '10002'
        fx.state.records = [(2, fx.actor, fx.player, 1, 1, fx.source, 0)]
        w.publish(w.now - 5)
        self.request('成长', 'failed', ack=False)
        self.request('成长', '')
        self.request('成长', 'one')
        self.request('成长', 'one')
        data = self.measure()
        self.assertEqual(data['metrics']['recommendation_access']['hits'], 0)
        self.assertEqual(data['unchanged_share']['eligible'], 1)
        self.assertEqual(data['coverage']['identifiable_visit_rows']['rate'], .5)
        fx.player, fx.state.records = first, original
        self.request('成长', 'two')
        data = self.measure()
        self.assertEqual(data['active_accounts'], 2)
        self.assertEqual(data['metrics']['recommendation_access']['rate'], 1)
        self.assertEqual(data['unchanged_share']['hits'], 0)

    def test_same_account_rebinding_preserves_account_but_breaks_the_snapshot_comparison(self):
        w = self.world()
        self.request('成长', 'before')
        self.request('成长', 'unchanged')
        fx = w.fx
        # New binding row, same game account and same verified score bytes.
        fx.state.records = [(101, fx.actor, fx.player, 1, 1, fx.source, 0)]
        self.request('成长', 'rebound')
        self.request('成长', 'after')
        data = self.measure()
        self.assertEqual(data['active_accounts'], 1)
        self.assertEqual(data['unchanged_share'], dict(hits=2, eligible=4, rate=.5))
        self.assertEqual(data['metrics']['recommendation_access']['rate'], 1.)

    def test_cli_exposes_totals_without_identifiers_and_rejects_a_missing_proof(self):
        w = self.world()
        self.request('成长', 'test-request')
        with sqlite3.connect(w.path) as conn:
            conn.execute("""INSERT INTO practice_event(player,chart,kind,event_key,publication,grade,
                            occurred_at,interval_end,reward_week,spec,detail,observed_at)
                            VALUES(?,'private-chart','play','fake','bad','A',?,?,?,'{}','{}',?)""",
                         (w.fx.player, w.now, w.now, self.week, w.now))
        out = StringIO()
        argv = ['visit_metrics_qa', '--world', str(w.fx.root), '--week', str(self.week),
                '--since', str(self.week), '--until', str(self.week + 2 * WEEK)]
        with patch('sys.argv', argv), redirect_stdout(out):
            main()
        text = out.getvalue()
        data = json.loads(text)
        self.assertEqual(data['scope'], 'synthetic_qa')
        self.assertEqual(data['coverage']['play_clock']['rate'], 0)
        self.assertIsNone(data['metrics']['practice_return_7d']['rate'])
        for private in ('private-chart', 'test-request', w.fx.player, w.fx.actor, w.fx.publication['commitId']):
            self.assertNotIn(private, text)

    def test_stale_identity_cannot_reuse_another_accounts_trusted_clock(self):
        w = self.world()
        w.play()
        settle_for_sheet(*self.owner, w.now)
        with sqlite3.connect(w.path) as conn:
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute("INSERT INTO player SELECT 'other',created_at,first_publication,last_publication "
                         "FROM player LIMIT 1")
            # Preserve the original time, grade, attribution and observation
            # pair. A different owner in the ledger invalidates the evidence.
            conn.execute("""INSERT INTO practice_event(player,chart,kind,event_key,publication,grade,
                            occurred_at,interval_start,interval_end,reward_week,spec,detail,observed_at)
                            SELECT 'other',chart,kind,event_key,publication,grade,occurred_at,interval_start,
                            interval_end,reward_week,spec,detail,observed_at FROM practice_event
                            WHERE kind='play' LIMIT 1""")
            conn.execute("""INSERT INTO practice_observation(player,chart,started_at,baseline,observation)
                            SELECT 'other',chart,started_at,baseline,observation FROM practice_observation""")
        data = self.measure()
        self.assertEqual(data['coverage']['play_clock'], dict(hits=1, eligible=2, rate=.5))
        self.assertEqual(data['metrics']['practice_return_7d']['eligible'], 1)

    def test_recommendation_route_owner_only_after_ack_with_a_stable_key(self):
        import test_rotation_route

        fixture = test_rotation_route.RotationRoute()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.w = w = fixture.native_world(pool=[World.pool()[0]])
        self.week = week_start(w.now)
        fixture.call('query')
        receipt = w.fx.store.held_receipt()
        self.assertEqual(json.loads(receipt['growth'])['request_key'], '')
        initial = self.measure()
        self.assertEqual(initial['coverage']['unidentified_sheet_rows'], 1)
        self.assertEqual(initial['metrics']['recommendation_access']['eligible'], 0)

        def query(number, *, owner=True):
            with patch.object(test_rotation_route, 'SimpleNamespace', partial(SimpleNamespace, message_id=number)):
                fixture.call('query', owner=owner)

        query(1, owner=False)
        fixture.fail_at = len(fixture.sent) + 1
        with self.assertRaises(TimeoutError):
            query(2)
        fixture.fail_at = None
        self.assertEqual(self.measure()['coverage']['held_sheet_accounts'], 0)
        query(2)
        query(2)
        self.assertEqual(self.measure()['coverage']['held_sheet_accounts'], 1)
        self.assertEqual(w.fx.store.held_receipt(), receipt)
        with sqlite3.connect(w.path) as conn:
            self.assertEqual(conn.execute("SELECT kind FROM makina_visit").fetchall(), [('held_sheet',)])
        # All goals now stand completed. This is still a nonempty delivered
        # recommendation, even though it cannot issue another action.
        w.play()
        fixture.current, fixture.publication = w.fx.current, w.fx.publication
        query(3)
        cards = [c for section in fixture.rendered[-1].sections for c in section.cards]
        self.assertEqual([c.done for c in cards], [True])
        self.assertEqual(fixture.rendered[-1].action_ids, ())
        with sqlite3.connect(w.path) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM makina_visit WHERE kind='held_sheet'").fetchone()[0], 2)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM reward').fetchone()[0], 0)
        self.assertEqual(w.fx.store.held_receipt(), receipt)

    def test_official_fallback_and_retries_create_only_one_active_receipt(self):
        from nonebot.exception import FinishedException
        from taiko_bot.runtime.player import makina
        from taiko_bot.runtime.player.center import helpers

        w = self.world()
        pushed = []
        event = SimpleNamespace(id='official-id', group_openid='room')
        key = platform_key(event, w.fx.actor, 'makina 成长')
        self.assertEqual(len(key), 64)
        self.assertEqual(platform_key(SimpleNamespace(), w.fx.actor, 'makina 成长'), '')
        self.assertNotEqual(platform_key(SimpleNamespace(id=event.id, group_openid='other'),
                                         w.fx.actor, 'makina 成长'), key)

        async def send(_):
            raise RuntimeError('40034128')  # QQ passive reply limit

        async def fallback(*, group_openid, message):
            self.assertEqual(self.measure()['active_accounts'], 0)
            pushed.append(group_openid)

        async def finish():
            raise FinishedException()

        matcher = SimpleNamespace(send=send, finish=finish, bot=SimpleNamespace(send_to_group=fallback))

        async def deliver(text, verify, *, controls):
            return await makina.send_verified(helpers, matcher, event, text, verify, controls=controls)

        for _ in range(2):
            asyncio.run(handle_text(w.fx.actor, 'makina 成长', w.fx.reader, w.engine, deliver,
                                    request_key=key, clock=lambda: w.now))
        self.assertEqual(pushed, [event.group_openid])
        self.assertEqual(self.measure()['unchanged_share']['eligible'], 1)
        with sqlite3.connect(w.path) as conn:
            self.assertEqual(conn.execute('SELECT request_key FROM makina_visit').fetchall(), [(key,)])

    def test_official_retry_after_initial_query_cannot_open_another_recommendation_week(self):
        import test_rotation_route

        fixture = test_rotation_route.RotationRoute()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.w = w = fixture.native_world(pool=[World.pool()[0]])
        fixture.official = True
        self.week = week_start(w.now)
        # The first response sent a new sheet. The same QQ event retried on
        # Monday takes the held route, but represents only one request.
        event = partial(SimpleNamespace, id='official-event', group_openid='official-room')
        with patch.object(test_rotation_route, 'SimpleNamespace', event):
            fixture.call('query')
            w.now += WEEK
            fixture.call('query')
        request = json.loads(w.fx.store.held_receipt()['growth'])['request_key']
        self.assertEqual(request, platform_key(event(), w.fx.actor, '推荐歌曲'))
        first = self.measure()
        self.assertEqual(first['metrics']['recommendation_access']['eligible'], 1)
        self.assertEqual(first['coverage']['identifiable_new_sheet_rows']['rate'], 1)
        self.assertNotIn(request, json.dumps(first))
        later = self.measure(week=self.week + WEEK)
        self.assertEqual(later['metrics']['recommendation_access']['eligible'], 0)
        self.assertEqual(later['coverage']['repeated_sheet_rows'], 1)
        another = partial(SimpleNamespace, id='different-event', group_openid='official-room')
        with patch.object(test_rotation_route, 'SimpleNamespace', another):
            fixture.call('query')
        self.assertEqual(self.measure(week=self.week + WEEK)['metrics']['recommendation_access']['eligible'], 1)

    def test_held_sheet_retry_ack_cross_week_keeps_the_original_delivery(self):
        w = self.world()
        original = w.fx.store.held_receipt()
        w.now += WEEK
        with w.fx.reader.grant(w.fx.actor) as grant:
            args = (w.engine.ledger, w.fx.player, 'held', w.now, grant.verify)
            self.assertTrue(held_sheet(*args))
            self.assertFalse(held_sheet(*args))
        data = self.measure(week=self.week + WEEK)
        self.assertEqual(data['coverage']['new_sheet_accounts'], 0)
        self.assertEqual(data['coverage']['held_sheet_accounts'], 1)
        self.assertEqual(data['metrics']['recommendation_access']['rate'], 0)
        self.assertEqual(data['active_accounts'], 0)
        self.request('成长', 'visit')
        self.assertEqual(self.measure(week=self.week + WEEK)['metrics']['recommendation_access']['rate'], 1)
        self.assertEqual(w.fx.store.held_receipt(), original)

    def test_subject_matches_default_memory_and_successful_equipment_only(self):
        from taiko_bot.makina.collection_catalog import BY_NUMBER
        from taiko_bot.makina.memory_projection import ENTRIES

        w = self.world(spare=True)
        w.play()
        self.request('结算', 'settled')
        self.request('商品 1', 'quote')
        self.request('兑换 1', 'paid')
        self.request('装备 1', 'success')
        self.request('装备 9999', 'unowned')
        self.request('试戴 1', 'preview')
        self.request('回忆', 'list')
        visible = self.request('回忆详情', 'implicit')
        self.request('回忆详情 9999', 'missing')
        with sqlite3.connect(w.path) as conn:
            subjects = dict(conn.execute('SELECT request_key,subject FROM makina_visit'))
        self.assertEqual(subjects['success'], BY_NUMBER[1].id)
        for key in ('settled', 'quote', 'paid', 'unowned', 'preview', 'list', 'missing'):
            self.assertEqual(subjects[key], '', key)
        number, name, *_ = ENTRIES[subjects['implicit']]
        self.assertIn(name, visible)
        w.now += DAY
        self.request(f'回忆详情 {number}', 'explicit')
        self.assertEqual(self.measure()['metrics']['memory_revisit_28d']['rate'], 1.)

    def test_memory_selection_and_first_equipment_are_proven_independently_of_visit_ack(self):
        w = self.world(spare=True)
        self.request('回忆详情 1', 'missing')
        w.play()
        self.request('结算', 'settled')
        self.request('回忆详情 1', 'first')
        self.request('商品 1', 'quote')
        self.request('兑换 1', 'paid')
        self.request('装备 1', 'equip-no-ack', ack=False)
        w.now += DAY
        self.request('回忆详情 1', 'second')
        data = self.measure()
        self.assertEqual(data['coverage']['purchase_accounts'], 1)
        self.assertEqual(data['metrics']['equipped_14d']['rate'], 1)
        self.assertEqual(data['metrics']['memory_revisit_28d']['rate'], 1)
        self.assertEqual(data['metrics']['unchanged_engagement']['rate'], 1)
        self.assertEqual(data['metrics']['practice_return_7d']['rate'], 1)
        with sqlite3.connect(w.path) as conn:
            self.assertEqual(conn.execute("SELECT subject FROM makina_visit WHERE page='回忆详情' ORDER BY id").fetchall(),
                             [('',), ('practice',), ('practice',)])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM makina_visit WHERE page='装备'").fetchone()[0], 0)

    def test_a_theme_set_counts_through_its_pieces_and_a_letter_through_its_payload(self):
        w = self.world()
        w.play()
        settle_for_sheet(*self.owner, w.now)
        opened = w.now - 100
        with sqlite3.connect(w.path) as conn:
            player = w.fx.player
            chart = conn.execute("SELECT chart FROM practice_event WHERE kind='play' AND grade='A' "
                                 'AND occurred_at>? LIMIT 1', (opened,)).fetchone()[0]
            conn.execute("INSERT INTO purchase(player,item_id,price,catalog_version,purchased_at,source_reference) "
                         "VALUES(?,'piece',5,'v/1',?,'catalog/v/1/set/piece')", (player, w.now))
            for kind, start, payload in (('week', 100, dict(next=[dict(target=7, chart=chart)])),
                                         ('week', 200, dict(next=[]))):
                conn.execute('INSERT INTO makina_review(player,kind,start_at,end_at,basis,payload,created_at,updated_at) '
                             "VALUES(?,?,?,?,'',?,1,1)", (player, kind, start, start + 1, json.dumps(payload)))
            for n, (at, page, subject) in enumerate((
                    (opened, '回信', 'week/100'), (opened, '回信', 'week/200'), (opened, '回信', 'week/bad'),
                    (w.now, '清单', 'add/7'), (w.now + 1, '装备', 'set'))):
                conn.execute('INSERT INTO makina_visit(player,request_key,delivered_at,page,subject) VALUES(?,?,?,?,?)',
                             (player, f'r{n}', at, page, subject))
        data = self.measure()
        for metric in (data['metrics']['equipped_14d'], data['letter_to_list'], data['letter_to_play']):
            self.assertEqual((metric['hits'], metric['eligible']), (1, 1))
        self.assertEqual(data['coverage']['purchase_accounts'], 1)

    def test_ack_recovery_rotation_and_background_settlement_never_create_active_visit(self):
        w = self.world()
        w.deliver()
        w.play()
        for _ in range(2):
            settle_for_sheet(*self.owner, w.now)
        paths = (w.path, w.fx.store.path)
        before = [sha256(f.read_bytes()).digest() for f in paths]
        data = self.measure()
        self.assertEqual([sha256(f.read_bytes()).digest() for f in paths], before)
        self.assertEqual(data['coverage']['new_sheet_accounts'], 1)
        self.assertEqual(data['coverage']['exact_play_accounts'], 1)
        self.assertEqual(data['active_accounts'], 0)
        self.assertEqual(data['metrics']['recommendation_access']['rate'], 0)
        self.assertEqual(data['metrics']['practice_return_7d']['rate'], 0)
        self.assertNotIn(w.fx.player, json.dumps(data))

    def test_only_a_scoped_acknowledged_sheet_counts_no_copy_of_private_scores(self):
        w = self.world()
        receipt = w.fx.store.held_receipt()
        ids, growth = json.loads(receipt['actions']), json.loads(receipt['growth'])
        for context in (None, dict(growth, player='foreign'), dict(growth, batch='unknown'),
                        dict(growth, actions=[]), dict(growth, publication='unknown')):
            w.fx.store.deliver(receipt['batch'], ids, record_sheet=True, growth=context,
                               timestamp=iso(w.now + WEEK))
        w.fx.store.deliver(receipt['batch'], ids, record_sheet=True, growth=growth, timestamp='2026-12-02')
        data = self.measure(week=self.week + WEEK)
        self.assertEqual(data['coverage']['unverified_sheet_rows'], 5)
        self.assertEqual(data['coverage']['undated_sheet_rows'], 1)
        self.assertIsNone(data['metrics']['recommendation_access']['rate'])

    def test_new_sheet_retries_are_deduplicated_across_weeks_and_legacy_is_explicit(self):
        w = self.world()
        receipt = w.fx.store.held_receipt()
        ids, growth = json.loads(receipt['actions']), json.loads(receipt['growth'])
        self.assertEqual(self.measure()['coverage']['legacy_sheet_rows'], 1)
        request = sha256(b'owner-query').hexdigest()
        # An older ACK may be recorded later. Use its delivery clock.
        for delay, key in ((WEEK, request), (0, request), (WEEK, ''), (WEEK, 'invalid'), (WEEK, None)):
            w.fx.store.deliver(receipt['batch'], ids, record_sheet=True,
                               growth=dict(growth, request_key=key), timestamp=iso(w.now + delay))
        self.assertEqual(self.measure()['coverage']['identifiable_new_sheet_rows']['rate'], .5)
        data = self.measure(week=self.week + WEEK)
        self.assertEqual(data['coverage']['repeated_sheet_rows'], 1)
        self.assertEqual(data['coverage']['unidentified_sheet_rows'], 1)
        self.assertEqual(data['coverage']['unverified_sheet_rows'], 2)
        self.assertIsNone(data['metrics']['recommendation_access']['rate'])

    def test_empty_visit_request_and_invalid_score_digest_never_establish_a_match(self):
        w = self.world()
        with sqlite3.connect(w.path) as conn:
            conn.executemany("""INSERT INTO makina_visit(player,request_key,delivered_at,page,score_key)
                                VALUES(?,?,?,'成长','missing')""",
                             [(w.fx.player, key, w.now) for key in ('', 'one', 'two')])
        data = self.measure()
        self.assertEqual(data['coverage']['unidentified_rows'], 1)
        self.assertEqual(data['unchanged_share'], dict(hits=0, eligible=2, rate=0.))

    def test_owner_and_binding_must_match_the_scoped_observations(self):
        w = self.world()
        receipt = w.fx.store.held_receipt()
        ids, growth = json.loads(receipt['actions']), json.loads(receipt['growth'])
        key = next(iter(growth['observations']))
        missing = dict(growth['observations'])
        del missing[key]
        wrong = dict(growth['observations'])
        wrong[key] = dict(wrong[key], player='foreign')
        for context in (dict(growth, binding='a'*64), dict(growth, source='hiroba'),
                        dict(growth, observations={}), dict(growth, observations=wrong),
                        dict(growth, observations=missing)):
            w.fx.store.deliver(receipt['batch'], ids, record_sheet=True, growth=context,
                               timestamp=iso(w.now + WEEK))
        data = self.measure(week=self.week + WEEK)
        self.assertEqual(data['coverage']['unverified_sheet_rows'], 5)
        self.assertIsNone(data['metrics']['recommendation_access']['rate'])

    def test_legacy_no_table_is_not_measured_zero_and_reader_refuses_non_qa_access(self):
        w = self.world()
        with sqlite3.connect(w.path) as conn:
            conn.execute('DROP TABLE makina_visit')
        self.assertIsNone(self.measure()['metrics'])
        for key in ('TAIKO_DA2_RUN_ID', 'TAIKO_DA2_MODE'):
            with patch.dict(os.environ, {key: 'qa-refusal'}), self.assertRaises(ValueError):
                self.measure()
        with sqlite3.connect(w.path) as conn:
            conn.execute('PRAGMA user_version=9999')
        with self.assertRaises(ValueError):
            self.measure()
        with self.assertRaises(ValueError):
            read_qa(Path(__file__).resolve().parent, Window(self.week, self.week, self.week + WEEK))

    def test_read_only_adapter_rejects_active_and_aliased_files(self):
        w = self.world()
        sidecar = Path(str(w.path) + '-wal')
        sidecar.touch(exist_ok=False)
        with self.assertRaises(ValueError):
            self.measure()
        sidecar.unlink()
        alias = w.path.with_name('alias.sqlite3')
        alias.hardlink_to(w.path)
        with self.assertRaises(ValueError):
            self.measure()
        alias.unlink()
        w.path.rename(alias)
        w.path.symlink_to(alias)
        with self.assertRaises(ValueError):
            self.measure()

    def test_late_play_observation_cutoff_and_pre_rollout_frequency(self):
        w = self.world()
        w.play()
        observed = w.now
        w.now += 2 * WEEK
        settle_for_sheet(*self.owner, w.now)
        self.assertEqual(self.measure(until=observed + WEEK)['coverage']['exact_play_accounts'], 0)
        self.assertEqual(self.measure()['coverage']['exact_play_accounts'], 1)
        w.now = self.week + 3 * WEEK
        self.request('成长', 'same')
        self.request('成长', 'same')
        data = self.measure(week=self.week + 3 * WEEK, since=self.week + 3 * WEEK)
        self.assertEqual(data['unchanged_share']['eligible'], 1)
        self.assertEqual(set(data['baseline']), {'one_week'})

    def test_interval_only_play_does_not_use_sync_or_ledger_time_for_seven_day_return(self):
        w = self.world(source='hiroba')
        w.now += 1000
        w.publish(w.now - 5)
        settle_for_sheet(*self.owner, w.now)
        w.play()
        settle_for_sheet(*self.owner, w.now)
        data = self.measure()
        self.assertEqual(data['coverage']['uncertain_play_accounts'], 1)
        self.assertEqual(data['coverage']['exact_play_accounts'], 0)
        self.assertIsNone(data['metrics']['practice_return_7d']['rate'])
        # The same bounded proof is still sufficient to establish a
        # pre-rollout week of practice without guessing an exact play time.
        w.now = self.week + WEEK
        self.request('成长', 'new-week')
        later = self.measure(week=w.now, since=w.now)
        self.assertEqual(set(later['baseline']), {'one_week'})
