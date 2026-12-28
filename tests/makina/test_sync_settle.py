"""Compare against an independent two-step replay, then interrupt every side of the write."""
import asyncio
from dataclasses import replace
import os
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experience import World
from qq_roundtrip import args, event, WireBot
from taiko_bot.makina import service, sync_settle
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.release_calendar import ANCHOR, WEEK
from taiko_bot.makina.request_identity import update_claim
from taiko_store.publication import PublicationStore

COMMAND = 'makina 更新并结算'


def history(w):
    with w.engine.ledger.snapshot() as db:
        return tuple([tuple(row) for row in db.execute('SELECT ' + q)] for q in (
            'week,kind,raw,exp,sand,bond FROM reward ORDER BY id',
            'kind,chart,reward_week FROM practice_event ORDER BY id',
            'week,slot,chart,growth FROM weekly_reward_opportunity ORDER BY week,slot',
            'exp,sand,bond FROM profile'))


class Session:
    def __init__(self, directory, source):
        self.w = World(directory, source=source, start=ANCHOR + 600)
        self.calls = self.celebrations = 0
        self.kind = 'group' if source == 'wahlap' else 'c2c'

    async def sync(self, summary):
        self.calls += 1
        w = self.w
        previous = w.fx.current
        w.play()  # Exclusive writer would block if the command were still holding an old score lease.
        store = PublicationStore(w.fx.userdata, w.fx.player)
        with store.shared():
            summary.capture(store, previous, w.fx.current)
        return dict(ok=True, danPromotion=dict(grade=6, gold=True))

    async def celebrate(self, grant, result):
        grant.verify()
        self.celebrations += 1

    async def ask(self, key, sync=None, *, deliver=True, text=COMMAND, open_runtime=None):
        w, replies = self.w, []
        message = event(self.kind, text, key=key)

        async def post(reply, verify):
            if verify:
                verify()
            replies.append(reply)
            if deliver is None:
                raise TimeoutError('unknown')
            wire = WireBot()
            result = await wire.deliver(message, reply, verify)
            assert wire.keys == list(reply.keyboard)
            return result if deliver else False

        reader, engine = (None, None) if open_runtime else (w.fx.reader, w.engine)
        await service.handle_text(w.fx.actor, text, reader, engine, None, clock=lambda: w.now,
            sync=sync or self.sync, celebrate=self.celebrate, send_rendered=post, open_runtime=open_runtime,
            **args(message))
        assert len(replies) <= 1
        return replies[0] if replies else None


class Combined(unittest.IsolatedAsyncioTestCase):
    def new(self, source):
        scratch = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(scratch.cleanup)
        return Session(Path(scratch.name), source)

    async def test_same_facts_as_two_steps_across_new_year_and_week(self):
        for source in ('wahlap', 'hiroba'):
            session = self.new(source)
            w, original = session.w, self.new(source).w
            await w.command('makina')
            await original.command('makina')
            for offset in (3600, 4 * 86400 + 100, WEEK + 100):
                w.now = original.now = ANCHOR + offset
                original.play()
                await original.command('makina 结算')
                result = await session.ask('new' + str(offset))
                self.assertIn('结算完成', result.text)
                self.assertIn('推荐谱面', result.text)
                self.assertIn('自主练习', result.text)
                if offset == 3600:
                    rec, own = (75, 25) if source == 'wahlap' else (0, 100)
                    self.assertIn(f'推荐谱面 +{rec}　·　自主练习 +{own}', result.text)
                self.assertIn('初段金合格', result.text)
                self.assertEqual(history(w), history(original))
            self.assertEqual((session.calls, session.celebrations), (3, 3))

    async def test_failure_keeps_pending_data_only_explicit_retry_settles(self):
        for source in ('wahlap', 'hiroba'):
            s = self.new(source)
            await s.w.command('makina')
            before = history(s.w)
            s.w.play()
            for reason in ('cooldown', 'disabled', 'incomplete', 'credential', 'upstream'):
                async def failed(summary):
                    return dict(ok=False, message='account secret 123456', reason=reason)
                reply = await s.ask(reason, failed)
                self.assertIn('未结算', reply.text)
                self.assertNotRegex(reply.text, '123456|secret')
                self.assertEqual(history(s.w), before)
                self.assertEqual(dict(reply.keyboard)['只结算已有成绩'], 'makina 结算')
                self.assertIsNone(await s.ask(reason))
            with patch.object(s.w.engine, 'execute', side_effect=RuntimeError('interrupted')):
                reply = await s.ask('settle-failed')
                self.assertIn('成绩已更新，结算未完成', reply.text)
                self.assertEqual(history(s.w), before)
            retry = dict(reply.keyboard)['重试结算']
            self.assertEqual(retry, 'makina 结算')
            await s.ask('retry', text=retry)
            self.assertNotEqual(history(s.w), before)
            self.assertEqual(s.calls, 1)

    async def test_unknown_delivery_recovers_recorded_receipt_after_restart(self):
        for source in ('wahlap', 'hiroba'):
            s = self.new(source)
            await s.w.command('makina')
            with self.assertRaises(TimeoutError):
                await s.ask('event', deliver=None)
            before = history(s.w)
            s.w.engine = GrowthEngine(s.w.path)
            receipt = await s.ask('event')
            self.assertIn('未重复更新', receipt.text)
            self.assertIn('成长 +100', receipt.text)
            self.assertIsNone(await s.ask('event'))
            self.assertEqual(history(s.w), before)
            self.assertEqual((s.calls, s.celebrations), (1, 1))

    async def test_new_click_recovers_failed_delivery_without_another_pull(self):
        for source in ('wahlap', 'hiroba'):
            s = self.new(source)
            await s.w.command('makina')
            self.assertIn('结算完成', (await s.ask('failed', deliver=False)).text)
            before = history(s.w)
            s.w.engine = GrowthEngine(s.w.path)
            self.assertIn('未重复更新', (await s.ask('new')).text)
            self.assertIsNone(await s.ask('new'))
            self.assertIsNone(await s.ask('failed'))
            self.assertEqual(history(s.w), before)
            self.assertEqual((s.calls, s.celebrations), (1, 1))

    async def test_rejected_account_or_switched_back_cannot_settle(self):
        for source in ('wahlap', 'hiroba'):
            s = self.new(source)
            w = s.w
            await w.command('makina')
            before = history(w)
            binding = w.fx.provider.native_binding(w.fx.actor)

            async def switched(summary):
                result = await s.sync(summary)
                w.fx.provider.native_binding = lambda actor: replace(binding, revision='next')
                return result

            self.assertIn('绑定已变化', (await s.ask('changed', switched)).text)
            self.assertEqual(history(w), before)
            self.assertEqual(s.celebrations, 0)
            w.fx.provider.native_binding = lambda actor: replace(binding, current=False)
            self.assertIn('无法核对', (await s.ask('unselected')).text)
            w.fx.provider.native_binding = lambda actor: replace(binding, source='manual')
            self.assertIn('手动账号', (await s.ask('manual')).text)
            self.assertEqual(s.calls, 1)

    async def test_same_event_concurrent_delivery_and_new_provider_after_sync(self):
        for source in ('wahlap', 'hiroba'):
            s = self.new(source)
            w = s.w
            await w.command('makina')
            entered, release = asyncio.Event(), asyncio.Event()
            calls = []

            def create():
                calls.append(s.calls)
                return w.fx.reader, w.engine

            async def long_sync(summary):
                entered.set()
                await release.wait()
                return await s.sync(summary)

            first = asyncio.create_task(s.ask('long', long_sync, open_runtime=create))
            await entered.wait()
            self.assertIsNone(await s.ask('long'))
            release.set()
            self.assertIn('结算完成', (await first).text)
            self.assertEqual(calls, [0, 1])
            self.assertEqual(s.calls, 1)
            self.assertIsNone(await s.ask('long'))

    async def test_interruption_between_upstream_commit_and_growth(self):
        s = self.new('wahlap')
        await s.w.command('makina')
        request = args(event('group', COMMAND, key='interrupted'))['request_key']
        for committed in (False, True):
            self.assertTrue(update_claim(s.w.engine.ledger, request, s.w.now, committed=committed))
        self.assertIsNone(await s.ask('interrupted'))
        s.w.now += 61
        self.assertIn('重试结算', dict((await s.ask('interrupted')).keyboard))
        self.assertIsNone(await s.ask('interrupted'))
        self.assertEqual(s.calls, 0)

    async def test_missing_history_credits_only_verified_plays_then_repairs_once(self):
        from test_r2c_final_parity import interrupted_history
        for source in ('wahlap', 'hiroba'):
            s = self.new(source)
            w = s.w
            await w.command('makina')
            w.play()
            w.now += 120
            w.publish(w.now - 5)

            async def current(summary):
                store = PublicationStore(w.fx.userdata, w.fx.player)
                with store.shared():
                    summary.capture(store, w.fx.current, w.fx.current)
                return dict(ok=True)

            with interrupted_history(w):
                gap = await s.ask('gap', current)
                self.assertIn('仍待核实', gap.text)
                self.assertIn('成长 +75' if source == 'wahlap' else '成长 +0', gap.text)
            restored = await s.ask('restored', current)
            self.assertNotIn('仍待核实', restored.text)
            self.assertIn('成长 +25' if source == 'wahlap' else '成长 +100', restored.text)
            self.assertIn('成长 +0', (await s.ask('repeat', current)).text)

    async def test_another_process_cannot_repeat_an_unconfirmed_pull(self):
        s = self.new('hiroba')
        await s.w.command('makina')
        request = args(event('c2c', COMMAND, key='lost'))['request_key']
        child = await asyncio.create_subprocess_exec(sys.executable, '-c', '''
import sys
from pathlib import Path
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.request_identity import update_claim
assert update_claim(GrowthEngine(Path(sys.argv[1])).ledger, sys.argv[2], int(sys.argv[3]))
''', str(s.w.path), request, str(s.w.now))
        self.assertEqual(await child.wait(), 0)
        self.assertIsNone(await s.ask('lost'))
        s.w.now += 901
        unknown = await s.ask('lost')
        self.assertIn('未能确认', unknown.text)
        self.assertEqual(dict(unknown.keyboard)['只结算已有成绩'], 'makina 结算')
        self.assertIsNone(await s.ask('lost'))
        self.assertEqual(s.calls, 0)

    async def test_first_settlement_unchanged_and_expired_admission(self):
        for source in ('wahlap', 'hiroba'):
            s = self.new(source)

            async def unchanged(summary):
                store = PublicationStore(s.w.fx.userdata, s.w.fx.player)
                with store.shared():
                    summary.capture(store, s.w.fx.current, s.w.fx.current)
                return dict(ok=True)

            first = await s.ask('first', unchanged)
            self.assertIn('首次建立成长档案', first.text)
            before = history(s.w)
            second = await s.ask('second', unchanged)
            self.assertIn('未发现可确认的谱面成绩变化', second.text)
            self.assertIn('成长 +0', second.text)
            self.assertEqual(history(s.w), before)
            with patch.object(sync_settle, 'admission', side_effect=TimeoutError):
                self.assertIn('重试结算', dict((await s.ask('reject')).keyboard))

    async def test_merged_and_unbound(self):
        s = self.new('wahlap')
        s.w.fx.state.virtual = True
        self.assertIn('合并视图', (await s.ask('merged')).text)
        s.w.fx.state.records.clear()
        self.assertIn('先绑定', (await s.ask('unbound')).text)
        self.assertEqual(s.calls, 0)
