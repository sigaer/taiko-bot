"""Change the account, publication or catalog after every single fence. The next one must notice each time."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from experience_r2 import Room
from taiko_bot.makina import growth_sync
from taiko_bot.makina.native import NativeGrant, NativeReadError


class Alarm:
    """Count complete verifications and run one change directly after the chosen one."""
    def __init__(self, at=None, change=None):
        self.at, self.change, self.count, self.settled = at, change, 0, None
        original, synchronize = NativeGrant._verify, growth_sync.synchronize
        def verify(grant, player_id):
            original(grant, player_id)
            self.count += 1
            if self.count == self.at:
                self.change()
        def settle(*args, **kwargs):
            result = synchronize(*args, **kwargs)
            self.settled = self.count
            return result
        self.patches = (patch.object(NativeGrant, '_verify', verify), patch.object(growth_sync, 'synchronize', settle))

    def __enter__(self):
        for item in self.patches:
            item.start()
        return self

    def __exit__(self, *_):
        for item in self.patches:
            item.stop()


class FenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR'])
        self.addCleanup(temp.cleanup)
        self.w = Room(temp.name)
        self.serial = 0

    def changes(self):
        fx = self.w.fx
        records, raw = fx.state.records, fx.songs / 'song_data_raw.json'
        def switch():
            fx.state.records = [(2, fx.actor, '20002', 1, 1, fx.source, 0)]
        def merged():
            fx.state.virtual = True
        def replace_shelf(data):
            # Same-size rewrites can share a tmpfs clock tick. Use a distinct
            # inode for both swaps so the fixture always changes its stamp.
            staged = raw.with_suffix('.replacement')
            staged.write_bytes(data)
            staged.replace(raw)
        def catalog():
            rows = json.loads(shelf)
            next(row for row in rows if row['id'] == 10)['shelf_status'] = 1
            replace_shelf(json.dumps(rows).encode())
        def publication():
            head.write_text(json.dumps(dict(fx.publication, sequence=fx.publication['sequence'] + 1)))
        head = fx.userdata / '.taiko-publications' / fx.player / 'committed.json'
        shelf = raw.read_bytes()
        def restore():
            fx.state.records, fx.state.virtual = records, False
            head.write_text(json.dumps(fx.publication))
            if raw.read_bytes() != shelf:
                replace_shelf(shelf)
        return dict(switch=switch, merged=merged, catalog=catalog, publication=publication), restore

    def facts(self):
        with self.w.engine.ledger.snapshot() as conn:
            return {table: [tuple(row) for row in conn.execute(f'SELECT * FROM {table}')]
                    for table in ('makina_visit', 'makina_visit_event', 'reward', 'practice_event', 'profile')}

    async def attempt(self, command, at, change):
        sent = []
        self.serial += 1  # A delivered request is never answered twice, so each try is a new one.
        with Alarm(at, change) as alarm:
            async def receive(reply, verify):
                # Room has already passed the transport fence. This is the send itself.
                sent.append(alarm.count)
            try:
                await self.w.reply(command, key=f'fence/{self.serial}', receive=receive)
            except (NativeReadError, OSError, ValueError) as error:
                return alarm, sent, error
        return alarm, sent, None

    async def test_in_memory_stamp_compares_json_types_and_rechecks_canonical_key_order(self):
        from taiko_bot.portfolio.acceptance import digest
        fx = self.w.fx
        for field, changed in (('high_score', 820000.0), ('clear_cnt', True),
                               ('stage_cnt', 9), ('high_score', float('nan')), ('level', '4')):
            with self.subTest(field=field, changed=changed):
                with self.assertRaises(NativeReadError), fx.reader.grant(fx.actor) as grant:
                    row = grant.current['songs'][0]
                    self.assertEqual(grant.fingerprint, digest(grant.current))
                    row[field] = row.pop(field)
                    grant.verify()  # Legal change of ordering retains the signed projection.
                    row[field] = changed
                    grant.verify()
                    self.fail('A changed score escaped the in-memory fence')

    async def test_projection_cannot_mix_a_new_shelf_with_an_already_prepared_response(self):
        from taiko_bot.makina.display_catalog import load_catalog

        fx = self.w.fx
        chart = 'song:10:course:4'
        with self.assertRaises(NativeReadError) as changed, fx.reader.grant(fx.actor) as grant:
            original = grant.display_charts[chart]
            fx.set_offered(10, False)
            self.assertNotIn(chart, load_catalog(fx.songs))
            self.assertEqual(grant.display_charts[chart], original)
            with self.assertRaises(TypeError):
                grant.display_charts[chart] = original
            grant.verify()
            self.fail('a change to the live catalog must still stop delivery')
        self.assertEqual(changed.exception.code, 'changed')
        with fx.reader.grant(fx.actor) as grant:
            self.assertNotIn(chart, grant.display_charts)

    async def test_every_gap_of_a_repeated_view_is_covered(self):
        await self.w.two_gold()
        await self.w.reply('makina')
        for command in ('makina', 'makina 适用目标', 'makina 共同经历', 'makina 周计划'):
            clean, sent, error = await self.attempt(command, None, None)
            self.assertIsNone(error)
            transport, total = sent[0], clean.count
            # Issue, page, before render, transport, acknowledgement and release.
            self.assertLess(transport, total)
            for name, change in self.changes()[0].items():
                for at in range(1, total):
                    with self.subTest(command=command, change=name, after=at):
                        _, restore = self.changes()
                        before = self.facts()
                        try:
                            alarm, sent, error = await self.attempt(command, at, change)
                        finally:
                            restore()
                        self.assertIsNotNone(error)
                        self.assertEqual(alarm.count, at)  # The very next fence refused.
                        self.assertEqual(bool(sent), at >= transport)
                        if at < total - 1:
                            self.assertEqual(self.facts(), before)

    async def test_no_reward_is_committed_past_a_failed_fence(self):
        await self.w.reply('makina')
        # The reference is the same kind of settlement as the attempts below: one more play, no goal completed.
        # Completing a goal checks the grant more often and would move the commit to a later fence.
        self.w.practice(2, high_score=945000, best_score_rank=5)
        await self.w.reply('makina 结算')
        self.w.practice(12, high_score=820050)
        clean, sent, error = await self.attempt('makina 结算', None, None)
        self.assertIsNone(error)
        commit, transport, total = clean.settled, sent[0], clean.count
        self.assertLess(commit, transport)
        score = 820000
        for name in self.changes()[0]:
            for at in range(1, total):
                with self.subTest(change=name, after=at):
                    score += 100
                    self.w.practice(12, high_score=score)
                    changes, restore = self.changes()
                    before = self.facts()
                    try:
                        _, sent, error = await self.attempt('makina 结算', at, changes[name])
                    finally:
                        restore()
                    self.assertIsNotNone(error)
                    self.assertEqual(bool(sent), at >= transport)
                    after = self.facts()
                    if at <= commit:
                        self.assertEqual(after, before)
                    # Consume this practice normally so that the next gap starts from the same state.
                    await self.w.reply('makina 结算')
        with self.w.engine.ledger.transaction() as conn:
            total = conn.execute('SELECT SUM(exp),SUM(sand),SUM(bond) FROM reward').fetchone()
            self.assertEqual(tuple(total), tuple(conn.execute('SELECT exp,sand,bond FROM profile').fetchone()))

    async def test_a_deferred_read_never_leaves_its_block_unchecked(self):
        w = self.w
        with w.fx.reader.grant(w.fx.actor) as grant, Alarm() as alarm:
            grant.verify_read()
            self.assertEqual(alarm.count, 1)  # Outside a block it is complete at once.
            with grant.fenced():
                grant.verify_read()
                with grant.fenced():
                    grant.chart_input({'song:10:course:4'})
                self.assertEqual(alarm.count, 1)
            self.assertEqual(alarm.count, 2)
            with grant.fenced():
                grant.verify_read()
                grant.verify()
            self.assertEqual(alarm.count, 3)
            with grant.fenced():
                grant.verify(grant.player_id)
            with self.assertRaises(PermissionError), grant.fenced():
                grant.verify_read('20002')
        changes, restore = self.changes()
        with self.assertRaises(NativeReadError), w.fx.reader.grant(w.fx.actor) as grant:
            with grant.fenced():
                changes['switch']()
                grant.verify_read()
            self.fail('the block returned an unverified read')
        restore()
        # The score lease itself is checked at once, even inside a block.
        with w.fx.reader.grant(w.fx.actor) as grant:
            pass
        with self.assertRaises(PermissionError), grant.fenced():
            grant.verify_read()


if __name__ == '__main__':
    unittest.main()
