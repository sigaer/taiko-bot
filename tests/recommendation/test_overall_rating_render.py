from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
from taiko_application.score import ScorePresentationContext, RecommendationRenderer
from taiko_bot.overall_rating_render import OverallRatingRenderer, display_row, client_values


class OverallRatingRenderTests(unittest.TestCase):
    def test_uses_existing_ui_with_index_and_no_target_or_gain_details(self):
        row = dict(title='很长的曲名 Wonderful☆Song ～テストのための長い名前～' * 2,
            level=5, stars=10, song_id=1234, accuracy_step=.005, accuracy=.97,
            target_accuracy=.975, target_good=950, target_ok=50, target_miss=0,
            rating_gain=.001234, target_rating=10.400274)
        values = display_row(row, index=0, count=1)
        self.assertEqual(values['current_accuracy'], '97.00%')
        self.assertEqual(values['recommendation_index'], '100.0')
        self.assertEqual(client_values(dict(no='1', song_id='1234', name='测试', **values))[-2:],
                         ['97.00%', '100.0'])
        scores = [float(display_row(row, index=i, count=3)['recommendation_index']) for i in range(3)]
        self.assertEqual(scores, [100., 50., 0.])
        self.assertNotIn('_render', OverallRatingRenderer.__dict__)
        self.assertTrue(issubclass(OverallRatingRenderer, RecommendationRenderer))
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
        with TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR')) as td:
            assets = Path(td)
            background = assets/'background.png'
            with Image.new('RGBA', (8, 8), (39, 81, 107, 255)) as image:
                image.save(background)
            icon = assets/'icons/diff/5.png'
            icon.parent.mkdir(parents=True)
            with Image.new('RGBA', (32, 32), (90, 20, 190, 255)) as image:
                image.save(icon)
            with Image.new('RGBA', (640, 80), (200, 100, 50, 255)) as profile:
                context = ScorePresentationContext(assets_base=assets, background_path=background,
                    font_path=str(font), profile_panel=profile, recommendations=[row],
                    song_star_map={(1234, 5): 10}, title='以下是可供参考的推荐歌曲', subtitle='综合Rating · 1 首')
                with patch.object(ImageDraw.ImageDraw, 'text', checked):
                    png = OverallRatingRenderer(context).render().getvalue()
            with Image.open(BytesIO(png)) as image:
                self.assertEqual(image.width, 1656)
                self.assertEqual(image.getpixel((0, 0)), (39, 81, 107))
                self.assertEqual(image.getpixel((40, 40)), (200, 100, 50))
                self.assertIn((90, 20, 190), image.getdata())
        for text in ('推荐指数', '精度', '97.00%', '100.0'):
            self.assertIn(text, calls)
        for text in ('目标', '提升', '档位', '百分点', '达到后', '97.500%', '+0.001234'):
            self.assertFalse(any(text in value for value in calls), text)
        self.assertTrue(any(text.endswith('…') for text in calls))
        if os.environ.get('QA_EVIDENCE_DIR'):
            (Path(os.environ['QA_EVIDENCE_DIR'])/'overall-rating-synthetic.png').write_bytes(png)
