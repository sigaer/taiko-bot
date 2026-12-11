"""Audit the current Makina page family under continuous practice."""
from dataclasses import replace
from io import BytesIO
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image
from scripts.makina.render_ui2_examples import PAGES, example
from taiko_bot.makina.presentation import image, render
from taiko_bot.makina.presentation.canvas import Canvas


class ContinuousPageLayouts(unittest.TestCase):
    def test_every_page_draws_its_intended_layout_without_losing_its_scene(self):
        seed = example()
        base = replace(seed, continuous=True, opportunities_used=9, opportunities_limit=12,
                       practice_total=len(seed.practices))
        pages = (*PAGES, ('26-focus', 'focus', None, {}), ('27-intensity', 'intensity', None, {}),
                 ('28-archived', 'archived_practices', None, {}), ('29-week-records', 'week_records', None, {}))
        # These lists deliberately group multiple goals by chart, with no numbered missions.
        grouped_lists = {'practices', 'commissions', 'archived_practices', 'week_records'}
        audit = []
        font = image.available_font('/unused')
        for name, page, selected, extra in pages:
            with self.subTest(page=page):
                reply = render(replace(base, page=page, selected_practice=selected, **extra))
                self.assertEqual(reply.screen is None, page in grouped_lists)
                drawn, original = [], Canvas.render
                def capture(canvas, *args, **kwargs):
                    drawn.extend(canvas.strings)
                    return original(canvas, *args, **kwargs)
                with patch.object(Canvas, 'render', capture), patch.object(image.layouts, 'generic',
                        wraps=image.layouts.generic) as generic:
                    data = image.render_text_image(reply, font).getvalue()
                self.assertEqual(generic.call_count, int(page in grouped_lists))
                with Image.open(BytesIO(data)) as picture:
                    self.assertEqual(picture.width, 1040)
                    self.assertGreater(picture.height, 200)
                (Path(os.environ['QA_EVIDENCE_DIR'])/f'page-{name}.png').write_bytes(data)
                audit.append(dict(page=page, layout='grouped cards' if page in grouped_lists else 'dedicated',
                                  drawn=drawn))
        (Path(os.environ['QA_EVIDENCE_DIR'])/'continuous-page-audit.json').write_text(
            json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')

    def test_short_confirmations_and_missing_item_feedback_stay_text(self):
        seed = example()
        for page in ('purchase_result', 'wear_result', 'equip_prompt', 'unequip_prompt', 'memory_detail', 'product'):
            with self.subTest(page=page):
                # An unavailable collection item must also keep its short fallback message.
                base = replace(seed, page=page, selected_practice=999 if page in ('memory_detail', 'product') else 1)
                expected = render(base)
                actual = render(replace(base, continuous=True))
                self.assertIsNone(actual.card)
                self.assertIsNone(actual.screen)
                self.assertEqual(actual.text, expected.text)
                self.assertEqual(actual.controls, expected.controls)
