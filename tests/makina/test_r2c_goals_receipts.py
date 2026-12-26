"""Retired goals may re-enter a sheet without losing pending practice or granting it to the new goal."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experience_r2 import Room
from test_r2b_goals import score, specialist
from taiko_bot.makina import continuous_targets, display_receipts as receipts
from taiko_bot.makina.release_calendar import ANCHOR
from taiko_bot.makina.service import sync_sheet_delivery
from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.batch import BatchStore
from taiko_bot.portfolio.makina_display import card


class ReceiptSets(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.root, self.player = Path(temp.name) / 'private', '10001'
        self.cards = []
        for batch in ('one', 'two'):
            scope = dict(batchId=batch, publicationId='current', sequence=3, fingerprint='test', catalogRevision='qa')
            shown = [card(score(i)) for i in (1, 2, 3)]
            receipts.save_displays(self.root, self.player, scope, shown)
            self.cards.extend(dict(item, **scope) for item in shown)

    def read(self, items, player=None, root=None):
        return receipts.read_displays(root or self.root, player or self.player, ((c, c['actionId']) for c in items))

    def receipt(self, item):
        return (self.root / 'recommendation-displays' / digest([self.player, item['batchId']])
                / (digest(item['actionId']) + '.json'))

    def test_mixed_order_duplicates_scope_checks_and_one_open_per_batch(self):
        first, second, *_ = self.cards
        last = self.cards[-1]
        wrong = dict(first, sequence=4)
        with patch.object(receipts, '_open_dir', wraps=receipts._open_dir) as opened:
            self.assertEqual(self.read([last, wrong, first, second, last]), [last, None, first, second, last])
            self.assertEqual(opened.call_count, 4)  # root, parent, two batches
        self.assertEqual(self.read(self.cards, player='10002'), [None] * 6)
        # Deletion or mutation after a successful lookup must be observed immediately.
        self.receipt(first).unlink()
        path = self.receipt(second)
        forged = json.loads(path.read_text())
        forged['action']['target'] += 1
        path.write_text(json.dumps(forged))
        self.assertEqual(self.read([last, first, second]), [last, None, None])
        forged['action']['unexpected'] = 'data outside the card schema'
        forged['checksum'] = digest([forged['account'], forged['action']])
        path.write_text(json.dumps(forged))
        self.assertEqual(self.read([second]), [None])
        path.write_bytes(b' ' * receipts._MAX_CARD_BYTES + b'{}')
        self.assertEqual(self.read([second]), [None])

    def test_symlinks_and_operational_failures_never_validate_a_card(self):
        first, second = self.cards[:2]
        alias = self.root.with_name('alias')
        alias.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(self.read([first], root=alias), [None])
        path = self.receipt(first)
        self.receipt(second).unlink()
        self.receipt(second).symlink_to(path)
        with self.assertRaises(OSError):
            self.read([second])
        former = path.parent.with_name('former')
        path.parent.rename(former)
        path.parent.symlink_to(former, target_is_directory=True)
        self.assertEqual(self.read([first, self.cards[-1]]), [None, self.cards[-1]])
        with patch.object(receipts.os, 'open', side_effect=PermissionError('denied')), \
                self.assertRaises(PermissionError):
            self.read([first])

    def test_postgres_lookup_verifies_each_exact_scope_even_when_pairs_repeat(self):
        first, second = self.cards[:2]
        def key(action):
            return action['batchId'], action['actionId']

        rows = {key(first): (first, digest([digest(self.player), first])), key(second): (second, 'bad')}
        with patch('da2.growth.read_cards', return_value=rows) as lookup, patch.dict(os.environ, TAIKO_DA2_RUN_ID='qa'):
            self.assertEqual(self.read([first, second, dict(first, fingerprint='bad'), first]),
                             [first, None, None, first])
            lookup.assert_called_once_with(self.player, set(rows))
            self.assertEqual(self.read([first], player='different'), [None])


class Reentry(unittest.IsolatedAsyncioTestCase):
    async def begin(self, cards, now=ANCHOR + 600):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        w = Room(temp.name, delivered=False)
        w.now = now
        w.publish(w.now - 30)
        w.fx.offer(cards)
        w.deliver()
        await w.reply('makina')
        return w

    def issue(self, w, chart):
        w.now += 30
        w.fx.offer([dict(score(chart, 970000), actionId='changed')])
        w.deliver()
        sync_sheet_delivery(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def check(self, w, *, self_chosen, gold, specialist=False):
        with w.engine.ledger.snapshot() as conn:
            plays = list(conn.execute("SELECT spec,detail FROM practice_event WHERE kind='play' ORDER BY id"))
            self.assertEqual(len(plays), 2)
            spec, detail = map(json.loads, plays[-1])
            self.assertEqual(spec.get('origin') == 'self', self_chosen)
            self.assertEqual(spec['behavior_category'] == 'specialist', specialist)
            self.assertEqual(detail['current_observation']['record']['high_score'], 955000)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM practice_event WHERE kind='gold'").fetchone()[0], gold)
            self.assertEqual(conn.execute('SELECT COUNT(slot) FROM weekly_reward_opportunity').fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM reward WHERE kind='PracticeReward'").fetchone()[0], 1)
            self.assertFalse(conn.execute('SELECT 1 FROM practice_evidence_gap').fetchone())
            offered = conn.execute("SELECT baseline FROM practice_target WHERE status='offered' "
                                   "AND json_extract(spec,'$.action.actionId')='changed'").fetchone()
            self.assertEqual(json.loads(offered[0])['record']['high_score'], 955000)

    async def test_already_gold_pending_play_is_self_chosen_before_the_next_goal(self):
        w = await self.begin([score(10)])
        w.practice(10, high_score=945000, best_score_rank=6)
        await w.reply('makina 结算')
        w.practice(10, high_score=955000, best_score_rank=7)
        self.issue(w, 10)
        for _ in range(2):
            await w.reply('makina 结算')
            self.check(w, self_chosen=True, gold=0)
        w.practice(10, high_score=975000)
        await w.reply('makina 结算')
        with w.engine.ledger.snapshot() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM practice_event WHERE kind='play'").fetchone()[0], 3)
            self.assertEqual(conn.execute('SELECT COUNT(slot) FROM weekly_reward_opportunity').fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM practice_event WHERE kind='goal' "
                                          "AND json_extract(spec,'$.action.actionId')='changed'").fetchone()[0], 1)

    async def test_old_pass_still_gets_gold_before_new_goal(self):
        w = await self.begin([score(10)])
        w.practice(10, high_score=901000, best_score_rank=6)
        await w.reply('makina 结算')
        w.practice(10, high_score=955000, best_score_rank=7)
        self.issue(w, 10)
        await w.reply('makina 结算')
        self.check(w, self_chosen=False, gold=1)

    async def test_delayed_ack_preserves_both_sides_of_its_baseline(self):
        w = await self.begin([score(10)])
        w.practice(10, high_score=945000, best_score_rank=6)
        await w.reply('makina 结算')
        w.practice(10, high_score=955000, best_score_rank=7)
        w.fx.offer([dict(score(10, 970000), actionId='delayed')])
        w.deliver()
        # No post-delivery sync before another independent Publication.
        w.practice(10, high_score=975000)
        for _ in range(2):
            await w.reply('makina 结算')
            with w.engine.ledger.snapshot() as conn:
                plays = [json.loads(detail)['current_observation']['record']['high_score']
                         for detail, in conn.execute("SELECT detail FROM practice_event WHERE kind='play'")]
                self.assertEqual(sorted(plays), [945000, 955000, 975000])
                detail, = conn.execute("SELECT detail FROM practice_event WHERE kind='goal' "
                                       "AND json_extract(spec,'$.action.actionId')='delayed'").fetchone()
                proof = json.loads(detail)
                self.assertEqual(proof['goal_baseline']['record']['high_score'], 955000)
                self.assertEqual(proof['current_observation']['record']['high_score'], 975000)
                self.assertEqual(conn.execute('SELECT COUNT(slot) FROM weekly_reward_opportunity').fetchone()[0], 1)

    async def test_specialist_and_prelaunch_chart_watch_survive(self):
        for first, now in ((specialist(10), ANCHOR + 600), (score(10), ANCHOR - 3600)):
            w = await self.begin([first], now=now)
            w.practice(10, high_score=945000, best_score_rank=6)
            await w.reply('makina 结算')
            w.practice(10, high_score=955000, best_score_rank=7)
            self.issue(w, 10)
            await w.reply('makina 结算')
            self.check(w, self_chosen=False, gold=0, specialist=first['module'] == 'specialist')

    async def test_new_sheet_authorizes_active_and_relevant_completed_only(self):
        w = await self.begin([score(2), score(10), score(12)])
        w.practice(2, 10, high_score=901000, best_score_rank=6)
        await w.reply('makina 结算')
        w.practice(2, high_score=920000)
        checked = set()
        examine = BatchStore.makina_action_statuses

        def tracked(store, grant, actions):
            actions = tuple(actions)
            checked.update(item['actionId'] for item in actions)
            return examine(store, grant, actions)

        with patch.object(BatchStore, 'makina_action_statuses', tracked):
            self.issue(w, 2)
        self.assertEqual(checked, {'changed', 'a2', 'a12'})
        self.assertNotIn('a10', checked)

    async def test_original_numeric_fields_do_not_alias_equivalent_float_values(self):
        w = await self.begin([score(10)])
        with w.fx.reader.grant(w.fx.actor) as grant:
            original, = grant.actions()
            impostors = [dict(original, **{key: float(original[key])}) for key in ('sequence', 'course', 'target')]
            result = grant.action_statuses([original, *impostors])
            self.assertEqual(result[digest(original)], 'available')
            self.assertEqual([result[digest(fake)] for fake in impostors], ['missing'] * len(impostors))

    async def test_one_chart_gap_reopens_only_the_affected_completed_goals(self):
        w = await self.begin([score(2), score(10)])
        w.practice(2, 10, high_score=955000, best_score_rank=7)
        await w.reply('makina 结算')
        with w.engine.ledger.transaction() as conn:
            self.assertFalse(continuous_targets._watch(conn, w.fx.player, True))
            # Reproduce a missing interval on one chart with its actual two endpoints.
            first, = conn.execute("SELECT detail FROM practice_event WHERE kind='play' "
                                  "AND chart='song:2:course:4'").fetchone()
            fact = json.loads(first)
            current, previous = fact['current_observation'], fact['previous_observation']
            conn.execute('INSERT INTO practice_evidence_gap VALUES(?,?,?,?,?,?)', (
                w.fx.player, current['chart'], current['publication'], current['sequence'], w.now,
                json.dumps(previous)))
            held = continuous_targets._watch(conn, w.fx.player, True)
            expected = {row[0] for row in conn.execute(
                "SELECT target_id FROM practice_event WHERE kind='goal' AND chart='song:2:course:4'")}
            self.assertEqual(set(held), expected)
            self.assertTrue(any(held.values()))
            self.assertIsNone(continuous_targets._watch(conn, w.fx.player, False))

    async def test_tail_gold_while_old_program_owned_a_gap_cannot_be_awarded_again(self):
        w = await self.begin([score(2)])
        w.practice(2, high_score=902000, best_score_rank=6)
        await w.reply('makina 结算')
        with w.engine.ledger.snapshot() as conn:
            before, = conn.execute("SELECT value FROM makina_progress WHERE kind='account' AND name='progress'").fetchone()
        w.practice(2, high_score=955000, best_score_rank=7)
        await w.reply('makina 结算')
        with w.engine.ledger.transaction() as conn:
            # Old code could append facts and leave a gap without updating the new projection.
            conn.execute("UPDATE makina_progress SET value=? WHERE kind='account' AND name='progress'", (before,))
            conn.execute("DELETE FROM makina_progress WHERE kind='gold'")
            target, raw = conn.execute("SELECT target_id,detail FROM practice_event WHERE kind='gold'").fetchone()
            item = json.loads(raw)
            current = item['current_observation']
            conn.execute('INSERT INTO practice_evidence_gap VALUES(?,?,?,?,?,?)', (
                w.fx.player, current['chart'], current['publication'], current['sequence'], w.now,
                json.dumps(item['previous_observation'])))
            self.assertTrue(continuous_targets._watch(conn, w.fx.player, True)[target])
