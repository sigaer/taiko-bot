"""Simulated render delays and a second dispatcher sharing only the durable ledger."""
import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

from experience_r2 import Room
from test_r2c_delivery import worker
from taiko_bot.makina import service, visits


async def slow(w, actor, case):
    sent = []
    key = 'render-' + case
    preflight, replace = asyncio.Event(), asyncio.Event()

    async def deliver(send):
        return await service.handle_text(
            actor, 'makina', w.fx.reader, w.engine, None, send_rendered=send,
            request_key=key, conversation='lab', clock=lambda: w.now)

    async def render(_reply, verify):
        preflight.set()
        await replace.wait()
        # Same last check as the real transport after render / media setup.
        verify()
        sent.append('first')

    async def redeliver(_reply, verify):
        verify()
        sent.append('second')
        if case == 'failed':
            return False

    first = asyncio.create_task(deliver(render))
    await asyncio.wait_for(preflight.wait(), 5)
    try:
        w.now += visits.LEASE + 1
        if case != 'alone':
            with worker():
                await deliver(redeliver)
    finally:
        replace.set()
        await asyncio.wait_for(first, 5)
    with w.engine.ledger.snapshot() as conn:
        visits_count = conn.execute('SELECT COUNT(*) FROM makina_visit WHERE request_key=?', (key,)).fetchone()[0]
    return sent, visits_count


RESULTS = {'alone': (['first'], 1), 'delivered': (['second'], 1), 'failed': (['second'], 0)}


def name_race(w, acknowledge_view, text='makina 称呼 小夏'):
    """Let a competing page acknowledge the same hint just after the write commits."""
    from taiko_bot.makina import relationship

    answers = []
    prepare = service._prepare

    def pause_after_commit(engine, grant, command, *args, **kwargs):
        ready = prepare(engine, grant, command, *args, **kwargs)
        if ready is not None and command.verb == 'r2.nickname':
            assert 'nickname/offer' in ready.receipt.events
            acknowledge_view()
        return ready

    async def save(reply, verify):
        verify()
        answers.append(reply.text)

    def submit():
        return asyncio.run(service.handle_text(
            w.fx.actor, text, w.fx.reader, w.engine, None, send_rendered=save,
            request_key='save-name', conversation='room-b', clock=lambda: w.now))

    with patch.object(relationship, 'act', wraps=relationship.act) as apply_name:
        with patch.object(service, '_prepare', pause_after_commit):
            assert submit()
        assert submit()  # redelivery of the same action
        assert apply_name.call_count == 1
    assert len(answers) == 1, answers
    with w.engine.ledger.snapshot() as conn:
        assert [r[0] for r in conn.execute("SELECT request_key FROM makina_visit WHERE page='称呼' "
                                            "ORDER BY request_key")] == ['save-name', 'view-name']
        assert [r[0] for r in conn.execute("SELECT request_key FROM makina_visit_event "
                                            "WHERE event_key='nickname/offer'")] == ['view-name']
        assert conn.execute('SELECT COUNT(*) FROM makina_send_intent').fetchone()[0] == 0
    return answers[0]


class LeaseBoundary(unittest.TestCase):
    def test_slow_render_does_not_repeat_another_dispatchers_message(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            w = Room(root)
            for case, expected in RESULTS.items():
                with self.subTest(case=case):
                    self.assertEqual(asyncio.run(slow(w, w.fx.actor, case)), expected)

    def test_an_acknowledged_hint_never_swallows_a_name_action(self):
        from test_r2b_bond import Case

        for name, expected in [('小夏', '记住啦'), ('默认', '恢复成默认'), ('[CQ:at,qq=all]', '没有保存')]:
            with self.subTest(name=name):
                fixture = Case()
                self.addCleanup(fixture.doCleanups)
                w = fixture.world()
                fixture.start(fixture.week)
                fixture.give(bond=8)

                def acknowledge_view():
                    with worker():
                        self.assertIsNotNone(fixture.send('makina 称呼', key='view-name'))

                answer = name_race(w, acknowledge_view, 'makina 称呼 ' + name)
                self.assertIn(expected, answer)
                self.assertEqual(fixture.rows("SELECT value FROM makina_setting WHERE name='nickname'"),
                                 [('小夏',)] if name == '小夏' else [])
