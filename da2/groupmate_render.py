"""Groupmate 0.1.0's two PNG callbacks for the installed pil-utils 0.2 API."""
from functools import partial
from io import BytesIO
from math import ceil

from PIL import Image
from pil_utils import Text2Image


def render(text, spacing=10, *, bbcode=False):
    # pil-utils 0.2 removed spacing and changed the first positional argument
    # of to_image to max_width. Preserve the plugin's line gap and padding.
    typeset = Text2Image.from_bbcode_text if bbcode else Text2Image.from_text
    rows = [typeset(line or ' ', 50) for line in text.split('\n')]
    width = max(1, ceil(max(row.longest_line for row in rows)))
    lines = [row.to_image(max_width=width, bg_color='white') for row in rows]
    height = sum(image.height for image in lines) + spacing * (len(lines) - 1)
    sheet = Image.new('RGB', (width + 40, height + 40), 'white')
    y = 20
    for image in lines:
        sheet.paste(image, (20, y))
        y += image.height + spacing
    result = BytesIO()
    sheet.save(result, format='PNG')
    result.seek(0)
    return result


def install():
    import nonebot_plugin_groupmate_taiko as plugin

    plugin.text_to_png = render
    plugin.bbcode_to_png = partial(render, bbcode=True)
