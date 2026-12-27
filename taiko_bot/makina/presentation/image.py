"""Makina pictures: one guarded entry point over the shared canvas and page layouts."""
from pathlib import Path
from taiko_bot.runtime.request_timing import measured

from . import chronicle, continuous_journal, copy, gallery, journal, layouts
from .canvas import Canvas, Fonts
from .models import Card, Panel, RenderedReply
from .safety import check_visible

# Every page with its own picture layout; render.PICTURES names the same pages.
PAGES = {**layouts.PAGES, **gallery.PAGES, **journal.PAGES, **chronicle.PAGES}


def practice_card(text):
    title, *blocks = text.split('\n\n')
    panels = []
    level = ''
    for block in blocks:
        if block in copy.LEVELS.values():
            level = block
            continue
        lines = block.splitlines()
        if len(lines) >= 2:
            label = ' · '.join(filter(None, (level, lines[0])))
            panels.append(Panel(label, lines[1], '\n'.join(lines[2:])))
        elif lines:
            panels.append(Panel(level, lines[0]))
    return Card(title, '', tuple(panels))


@measured("render.layout_draw_encode")
def render_text_image(reply, font_path):
    if not isinstance(reply, RenderedReply):
        raise TypeError('Makina image requires a RenderedReply DTO')
    card = reply.card or practice_card(reply.text)
    transcript = card.transcript()
    check_visible(transcript, reply.controls)
    check_visible(reply.text)
    check_visible(reply.caption)
    if len(transcript) > 12000:
        raise ValueError('Makina image exceeds its text budget')

    canvas = Canvas(Fonts(font_path), reply.player, reply.screen.theme if reply.screen else None)
    canvas.clickable = reply.keyboard is not None
    layout = PAGES.get(reply.screen.page) if reply.screen is not None else None
    if reply.screen is not None and reply.screen.feature is not None:
        from .. import features
        layout = features.layouts().get(reply.screen.page)
    if reply.screen is not None and reply.screen.continuous and reply.screen.feature is None:
        layout = continuous_journal.PAGES.get(reply.screen.page, layout)
    height = layout(canvas, reply.screen) if layout else layouts.generic(canvas, card)
    from .inline import finish_picture
    height = finish_picture(canvas, height, reply)
    # Fail closed on exactly what was drawn, not only on the transcript.
    check_visible('\n'.join(canvas.strings))
    # Interactive scenes are opened repeatedly. Retain the same 2x
    # antialiasing and pixels with a faster lossless PNG encode.
    return canvas.render(height, interactive=bool(reply.screen and reply.screen.companion))


def available_font(center):
    for path in (Path('/usr/share/fonts/SourceHanSansCN-Medium.otf'),
                 Path(center) / 'assets/fonts/FZPW_GBK.ttf'):
        if path.is_file():
            return path
    raise FileNotFoundError('Makina display font unavailable')
