from io import BytesIO
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from taiko_bot.overall_rating_recommendation import OverallRatingResult
from taiko_bot.overall_rating_render import display_rows, render


class OverallRatingRenderTests(unittest.TestCase):
    def test_targets_and_total_gains_are_explicit_and_long_titles_stay_inside_image(self):
        result = OverallRatingResult([dict(title='很长的曲名 Wonderful☆Song ～テストのための長い名前～' * 2,
            level=5, stars=10, song_id=1234, accuracy_step=.005, accuracy=.97,
            target_accuracy=.975, target_good=950, target_ok=50, target_miss=0,
            rating_gain=.001234, target_rating=10.400274)], 10.399040)
        row = display_rows(result)[0]
        self.assertEqual(row['accuracy'], '97.000% → 97.500%')
        self.assertEqual(row['gain'], '+0.001234')
        self.assertEqual(row['judgments'], '良 950 / 可 50 / 不可 0')
        font = Path('/usr/share/fonts/SourceHanSansCN-Medium.otf')
        if not font.exists():
            font = Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')
        original = ImageDraw.ImageDraw.text
        calls = []
        def checked(draw, xy, text, **kwargs):
            calls.append(text)
            box = draw.textbbox(xy, text, font=kwargs['font'])
            self.assertGreaterEqual(box[0], 0)
            self.assertLessEqual(box[2], draw._image.width)
            self.assertLessEqual(box[3], draw._image.height)
            return original(draw, xy, text, **kwargs)
        with patch.object(ImageDraw.ImageDraw, 'text', checked):
            png = render(result, font_path=font)
        with Image.open(BytesIO(png)) as image:
            self.assertEqual(image.width, 1080)
        self.assertIn('先小档位，再按综合 Rating 提升排序', calls)
        self.assertTrue(any('不能直接相加' in text for text in calls))
        if os.environ.get('QA_EVIDENCE_DIR'):
            (Path(os.environ['QA_EVIDENCE_DIR'])/'overall-rating-synthetic.png').write_bytes(png)
