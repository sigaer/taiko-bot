"""Same-content catalog rewrites keep frozen pools, players go first, and sheets carry a name."""
import gzip
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image

from taiko_bot.portfolio import policy, service, sheet_image
from taiko_bot.portfolio.bot import PUBLIC_FILES
from taiko_bot.portfolio.presentation import named, player_name, project_bot, render_image
from test_presentation_r21 import batch, stub_icon


def _rewrite(path, data, *, gz_mtime=None):
    """Replace the file the way the daily jobs do: new inode, new times, maybe same bytes."""
    temporary = path.with_name('.' + path.name + '.tmp')
    if gz_mtime is None:
        temporary.write_bytes(data)
    else:
        with open(temporary, 'wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', mtime=gz_mtime) as stream:
            stream.write(data)
    os.replace(temporary, path)
    later = time.time_ns() + 10**9
    os.utime(path, ns=(later, later))


class MaterialKey(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        base = Path(scratch.name)
        self.root, self.songs = base/'state', base/'songs'
        (self.root/'inputs').mkdir(parents=True)
        self.songs.mkdir()
        (self.root/'inputs/catalog.json').write_text('{}', encoding='utf-8')
        for name in PUBLIC_FILES:
            _rewrite(self.songs/name, f'{name} v1'.encode())
        self.index = b'{"schema":"index"}\n{"id":"song:1:course:4"}\n'
        _rewrite(self.root/'catalog-material.jsonl.gz', self.index, gz_mtime=1)

    def key(self):
        return policy.material_key(self.root, '7', self.songs)

    def test_same_content_rewrites_keep_the_key(self):
        before = self.key()
        for name in PUBLIC_FILES:
            _rewrite(self.songs/name, f'{name} v1'.encode())
        # The gzip header records a new write time; the payload is unchanged.
        _rewrite(self.root/'catalog-material.jsonl.gz', self.index, gz_mtime=2)
        self.assertEqual(self.key(), before)

    def test_content_changes_still_rebuild(self):
        before = self.key()
        _rewrite(self.songs/'song_data.json', b'song_data.json v2')
        changed = self.key()
        self.assertNotEqual(changed, before)
        _rewrite(self.root/'catalog-material.jsonl.gz', self.index + b'{"id":"song:2:course:4"}\n', gz_mtime=1)
        self.assertNotEqual(self.key(), changed)

    def test_a_missing_optional_input_stays_part_of_the_key(self):
        before = self.key()
        player = self.root/'inputs'/('player-' + policy.digest('7') + '.json')
        player.write_text(json.dumps(dict(playerId='7')), encoding='utf-8')
        self.assertNotEqual(self.key(), before)


class _Lock:
    def __init__(self, path):
        self.name = Path(path).name

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class CalculationPriority(unittest.TestCase):
    """The lock protocol, with the flock calls recorded instead of made."""

    def record(self, busy=1):
        calls = []

        def flock(stream, operation):
            calls.append((stream.name, operation))
            if stream.name == 'calculation.lock' and operation & FakeFcntl.LOCK_NB and busy and len(
                    [c for c in calls if c[0] == 'calculation.lock']) <= busy:
                raise BlockingIOError()

        class FakeFcntl:
            LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8
        FakeFcntl.flock = staticmethod(flock)
        return calls, FakeFcntl

    def run_slot(self, *, interactive, busy=1):
        calls, fake = self.record(busy)
        with TemporaryDirectory() as root, patch.object(service, 'fcntl', fake), \
                patch.object(service, '_lock_file', _Lock), \
                patch.object(service.time, 'sleep', lambda seconds: calls.append(('sleep', seconds))):
            if interactive:
                with service.interactive(), service._calculation_slot(root):
                    calls.append(('run', None))
            else:
                with service._calculation_slot(root):
                    calls.append(('run', None))
        return calls, fake

    def test_a_player_announces_itself_then_waits_for_the_slot(self):
        calls, f = self.run_slot(interactive=True)
        self.assertEqual(calls, [('calculation.priority', f.LOCK_SH), ('calculation.lock', f.LOCK_EX), ('run', None)])

    def test_background_never_blocks_on_the_slot_while_holding_priority(self):
        calls, f = self.run_slot(interactive=False)
        attempt = [('calculation.priority', f.LOCK_EX), ('calculation.lock', f.LOCK_EX | f.LOCK_NB),
                   ('calculation.priority', f.LOCK_UN)]
        self.assertEqual(calls, [*attempt, ('sleep', service.BACKGROUND_RETRY), *attempt, ('run', None)])

    def test_the_interactive_mark_does_not_leak(self):
        with service.interactive():
            self.assertTrue(service._INTERACTIVE.get())
        self.assertFalse(service._INTERACTIVE.get())


@unittest.skipIf(sys.platform == 'win32', 'needs real flock')
class CalculationPriorityOnLinux(unittest.TestCase):
    def test_a_waiting_player_goes_before_queued_background_work(self):
        order, release = [], {name: threading.Event() for name in ('bg1', 'player', 'bg2')}
        with TemporaryDirectory() as root, patch.object(service, 'BACKGROUND_RETRY', 0.01):
            def work(name, interactive):
                def run():
                    if interactive:
                        with service.interactive(), service._calculation_slot(root):
                            order.append(name)
                            release[name].wait(5)
                    else:
                        with service._calculation_slot(root):
                            order.append(name)
                            release[name].wait(5)
                thread = threading.Thread(target=run)
                thread.start()
                return thread
            threads = [work('bg1', False)]
            time.sleep(0.2)
            threads.append(work('player', True))
            time.sleep(0.2)
            threads.append(work('bg2', False))
            time.sleep(0.2)
            self.assertEqual(order, ['bg1'])
            for name in ('bg1', 'player', 'bg2'):
                release[name].set()
                time.sleep(0.2)
            for thread in threads:
                thread.join(5)
        self.assertEqual(order, ['bg1', 'player', 'bg2'])


class PlayerName(unittest.TestCase):
    def test_reads_the_in_game_name_like_other_score_images(self):
        self.assertEqual(player_name(dict(profile=dict(gameCostume=dict(mydon_name='どんちゃん')))), 'どんちゃん')
        self.assertEqual(player_name(dict(profile=dict(mydon_name=' 鼓手\x00A '))), '鼓手 A')
        for empty in (None, {}, dict(profile=None), dict(profile=dict(gameCostume=dict(mydon_name=7)))):
            self.assertEqual(player_name(empty), '')
        self.assertEqual(len(player_name(dict(profile=dict(mydon_name='长' * 80)))), 32)

    def test_unnamed_sheets_render_exactly_as_before(self):
        sheet = project_bot(batch())
        self.assertIs(named(sheet, ''), sheet)
        with patch.object(sheet_image, '_icon', side_effect=stub_icon), \
                patch.object(sheet_image, 'draw_text', wraps=sheet_image.draw_text) as draw:
            plain = render_image(sheet)
            texts = [call.args[2] for call in draw.call_args_list]
            draw.reset_mock()
            long = '很长的名字' * 40
            for name in ('鼓手 A', long):
                picture = render_image(named(sheet, name))
                self.assertNotEqual(picture, plain)
                with Image.open(BytesIO(picture)) as a, Image.open(BytesIO(plain)) as b:
                    self.assertEqual(a.size, b.size)
            drawn = [call.args[2] for call in draw.call_args_list]
            settlement = render_image(named(type(sheet)(sheet.sections, settlement=True), '鼓手 A'))
        self.assertTrue(settlement)
        self.assertIn('推荐歌曲', texts)
        self.assertIn('鼓手 A', drawn)
        clipped = next(text for text in drawn if text.startswith('很长的名字') and text != long)
        self.assertTrue(clipped.endswith('…'))


if __name__ == '__main__':
    unittest.main()
