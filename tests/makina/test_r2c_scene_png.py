"""A faster chat preview must decode to exactly the same RGB pixels."""
from io import BytesIO
from random import Random
import unittest
from unittest.mock import patch

from PIL import Image

from taiko_bot.makina.presentation import scene_png
from taiko_bot.makina.presentation.canvas import Canvas, Fonts
from taiko_bot.makina.presentation.image import available_font


class LosslessScenes(unittest.TestCase):
    def read(self, stream):
        with Image.open(BytesIO(stream.getvalue())) as check:
            self.assertEqual(check.format, 'PNG')
            check.verify()
        with Image.open(BytesIO(stream.getvalue())) as result:
            return result.mode, result.size, result.tobytes()

    def test_all_byte_values_and_stride_boundaries(self):
        rng = Random(310)
        for w, h, mode in ((1, 1, 'RGB'), (257, 13, 'RGB'), (1040, 27, 'RGB'),
                           (13, 99, 'RGBA'), (1040, 3847, 'RGB')):
            with self.subTest(width=w, height=h, mode=mode):
                image = Image.new(mode, (w, h), '#853af5')
                if h < 100:
                    image.frombytes(rng.randbytes(w * h * len(mode)))
                stream = BytesIO()
                scene_png.write(image, stream)
                self.assertEqual(self.read(stream), (mode, (w, h), image.tobytes()))

    def test_unexpected_padding_is_never_written(self):
        picture = Image.new('RGB', (3, 5), '#94df36')
        with patch.object(picture, 'tobytes', return_value=b'\xff' * 50):
            out = BytesIO()
            scene_png.write(picture, out)
        self.assertEqual(self.read(out), ('RGB', (3, 5), picture.tobytes()))

    def test_shared_canvas_with_anti_aliased_text_and_colour(self):
        canvas = Canvas(Fonts(available_font('/unused')))
        canvas.rect(33, 42, 932, 290, '#142444', radius=32)
        canvas.text(89, 109, '真希奈 · 练习记录 960,000 分', 39, '#ffffff')
        canvas.sparkle(907, 222, 21)
        reference = canvas.render(397)
        actual = canvas.render(397, interactive=True)
        self.assertEqual(actual.tell(), 0)
        self.assertEqual(self.read(actual), self.read(reference))
