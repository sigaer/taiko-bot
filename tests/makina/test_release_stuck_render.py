"""Keep long song suffixes, the actual breakthrough and the follow-up on the delivered picture."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experience_r2c_capture import _inspect
from experience_r2c_world import Studio
from taiko_bot.makina.presentation.canvas import Canvas, MAX_HEIGHT
from taiko_bot.makina.presentation.image import available_font, render_text_image


PLAYED = '夜行巴士的最后一站，山间萤火和车窗外连绵不断的海岸线，直到云层的另一端 ～海盐与夏风～'
NEXT = '黎明前最后一班列车，雨后的月台、灯火和等着我们重逢的车站，听见了远方一点一点清晰的声音 ～雪落星河～'


def _compact(value):
    return ''.join(value.split())


class LongTitles(unittest.TestCase):
    def picture(self, reply, slug, *phrases):
        rendered, original = [], Canvas.render

        def inspect(canvas, height, *args, **kwargs):
            _inspect(slug, canvas, height)
            self.assertLess(height, MAX_HEIGHT)
            rendered.extend(canvas.strings)
            return original(canvas, height, *args, **kwargs)

        with patch.object(Canvas, 'render', inspect):
            raw = render_text_image(reply, available_font('/unused')).getvalue()
        self.assertTrue(raw.startswith(b'\x89PNG'))
        for phrase in phrases:
            self.assertIn(_compact(phrase), _compact(reply.text))
            self.assertIn(_compact(phrase), _compact(''.join(rendered)))
        directory = Path(os.environ['QA_EVIDENCE_DIR']) / 'stuck-proof'
        directory.mkdir(exist_ok=True)
        (directory / f'{slug}.png').write_bytes(raw)

    def test_long_titles_before_and_after_upgrade(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as root:
            w = Studio(root, '枫')
            w.catalog[9]['song_name'], w.catalog[1]['song_name'] = PLAYED, NEXT
            for leaf in ('song_data.json', 'song_data_raw.json'):
                (w.fx.songs / leaf).write_text(json.dumps(w.catalog, ensure_ascii=False), encoding='utf-8')
            asyncio.run(w.say('makina'))
            w.sheet()
            w.play((10,), 900_000)
            self.picture(asyncio.run(w.say('makina 结算')), '01-ordinary', PLAYED, NEXT,
                         '挑战目标达成', '898,800 → 900,000 分', 'makina 适用目标')
            w.play((10,), 940_000, combo=True)
            self.picture(asyncio.run(w.say('makina 结算')), '02-gold-fc', PLAYED, NEXT,
                         '获得全连皇冠', '挑战目标 · 金合格', '900,000 → 940,000 分', 'makina 适用目标')
            self.picture(asyncio.run(w.say('makina 适用目标')), '03-suggestions', NEXT, '还差 410 分',
                         '还差 40,410 分', 'taikoupdate')
            self.picture(asyncio.run(w.say('makina 共同经历')), '04-history', PLAYED,
                         '09:08', '09:04', '挑战目标达成', '获得全连皇冠', '挑战目标 · 金合格')
            self.assertEqual(w.totals()['slots'], 1)
