"""A compact recommendation image for conditional total-Rating gains."""
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH, PAD = 1080, 32
INK, MUTED, GREEN = '#2c453a', '#59675e', '#207455'


def display_rows(result):
    courses = {4: '鬼', 5: '里'}
    return [dict(title=row['title'],
        chart=f"{courses[row['level']]} {row['stars']}星 · ID {row['song_id']} · +{row['accuracy_step'] * 100:g} 百分点档",
        accuracy=f"{row['accuracy'] * 100:.3f}% → {row['target_accuracy'] * 100:.3f}%",
        judgments=f"良 {row['target_good']} / 可 {row['target_ok']} / 不可 {row['target_miss']}",
        gain=f"+{row['rating_gain']:.6f}", after=f"达到后 {row['target_rating']:.6f}")
        for row in result.rows]


def _wrap(draw, text, font, width):
    lines, line = [], ''
    for char in text:
        if line and draw.textlength(line + char, font=font) > width:
            lines.append(line)
            line = ''
        line += char
    return [*lines, line]


def render(result, *, font_path):
    """Return an image only; acquiring private inputs remains the host's job."""
    font_path = Path(font_path)
    title_font = ImageFont.truetype(str(font_path), 42)
    body = ImageFont.truetype(str(font_path), 28)
    value = ImageFont.truetype(str(font_path), 25)
    small = ImageFont.truetype(str(font_path), 21)
    rows = display_rows(result)
    probe = Image.new('RGB', (1, 1))
    measure = ImageDraw.Draw(probe)
    layouts = [(_wrap(measure, row['title'], body, 455), row) for row in rows]
    heights = [max(112, len(lines) * 38 + 49) for lines, _ in layouts]
    probe.close()
    image = Image.new('RGB', (WIDTH, 286 + sum(heights) + 150), '#fff1c4')
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((PAD, 26, WIDTH - PAD, 173), radius=18, fill='#dae2cd')
    draw.text((PAD + 24, 41), '提升综合 Rating · V2', font=title_font, fill=INK)
    draw.text((PAD + 24, 102), f'当前 {result.current_rating:.6f} · {len(rows)} 首旧谱', font=body, fill=INK)
    draw.text((PAD + 24, 143), '先小档位，再按综合 Rating 提升排序', font=small, fill=MUTED)
    draw.text((PAD + 20, 200), '曲目', font=body, fill=INK)
    draw.text((535, 200), '当前 → 目标准确率', font=value, fill=INK)
    draw.text((844, 200), '综合提升', font=body, fill=INK)
    y = 250
    for (lines, row), height in zip(layouts, heights):
        draw.rounded_rectangle((PAD, y, WIDTH - PAD, y + height - 9), radius=12, fill='#fffdf4')
        for line_index, line in enumerate(lines):
            draw.text((PAD + 20, y + 12 + line_index * 38), line, font=body, fill=INK)
        draw.text((PAD + 20, y + 16 + len(lines) * 38), row['chart'], font=small, fill=MUTED)
        draw.text((535, y + 20), row['accuracy'], font=value, fill=INK)
        draw.text((535, y + 61), row['judgments'], font=small, fill=MUTED)
        draw.text((844, y + 16), row['gain'], font=body, fill=GREEN)
        draw.text((844, y + 61), row['after'], font=small, fill=MUTED)
        y += height
    for offset, text in enumerate((
        '准确率显示取近似值，良／可／不可给出对应的可实现目标。',
        '提升是单首达到目标后的独立试算值，多首收益不能直接相加。',
        '目标不代表达成概率。当前仅推荐国行在架鬼／里旧谱。',
    )):
        draw.text((PAD + 8, y + 20 + offset * 34), text, font=small, fill=INK)
    output = BytesIO()
    image.save(output, format='PNG')
    image.close()
    return output.getvalue()
