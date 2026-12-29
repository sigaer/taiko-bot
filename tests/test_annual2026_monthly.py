"""Monthly boarding pass checks with mock covers and synthetic play counts."""
from io import BytesIO

import cv2
import numpy as np
from PIL import Image, ImageFont
import pytest

from taiko_bot.runtime.player.center.annual2026 import monthly
from taiko_bot.runtime.player.center.annual2026.favorite import Month


def test_equal_spacing_linear_height_and_earliest_tie():
    peak, points = monthly.flight_plan([Month(n) for n in (0, 7, 14, 14, 21, 21) + (0,) * 6])
    assert peak == 5
    assert len({b[0] - a[0] for a, b in zip(points, points[1:])}) == 1
    assert points[0][1] > points[1][1] > points[2][1] == points[3][1]
    assert points[0][1] == points[-1][1] == 721
    assert points[1][1] + points[4][1] == 2 * points[2][1]
    assert points[-1][0] + 32 < 1075


@pytest.mark.parametrize("season,sid", [((12, 1, 2), 150), ((3, 4, 5), 178),
                                        ((6, 7, 8), 221), ((9, 10, 11), 519)])
def test_dragon_seasons_and_absent_artwork(tmp_path, season, sid):
    (tmp_path / "cover").mkdir()
    for month in season:
        assert monthly.dragon_details(tmp_path, month) == ("画师还没画完", "")
    (tmp_path / "cover" / f"{sid}.png").touch()
    for month in season:
        assert monthly.dragon_details(tmp_path, month) == (
            f"https://static.sakura-bot.cn/cover/{sid}.png", "夏龙曲绘：Bug_Shama" if sid == 221 else ""
        )


@pytest.mark.parametrize("cover", [True, False])
def test_monthly_page_empty_month_and_scannable_qr(monkeypatch, tmp_path, cover):
    layers = tmp_path / "taiko2026"
    layers.mkdir()
    Image.new("RGB", (1600, 900), "#c5dfff").save(layers / "monthly.png")
    Image.new("RGBA", (40, 24), "blue").save(layers / "plane.png")
    for name in ("cloud-trail-long", "cover-ring", "cover-mask", "month-circle"):
        Image.new("RGBA", (40, 40), "white").save(layers / f"{name}.png")
    (tmp_path / "cover").mkdir()
    Image.new("RGB", (64, 64), "red").save(tmp_path / "cover/1.png")
    if cover:
        (tmp_path / "cover/221.png").touch()
    monkeypatch.setattr(monthly, "song_index", lambda _: {1: {"song_name": "A long title" * 5}})
    font = ImageFont.truetype("DejaVuSans.ttf", 72)
    monkeypatch.setattr(monthly.ImageFont, "truetype", lambda *args: font)
    months = [Month()] * 12
    months[6] = Month(80, 1)
    page = monthly.monthly_page(tmp_path, months, font).convert("RGB")
    _, points = monthly.flight_plan(months)
    x = points[0][0]
    assert page.getpixel((x, 721)) == (0, 0, 255)
    assert page.crop((x - 15, 460, x + 15, 700)).getcolors() == [(30 * 240, page.getpixel((0, 0)))]
    assert page.getpixel((x + 39, 721)) != page.getpixel((0, 0))  # route between empty months
    assert page.getpixel((points[6][0], 300)) == (255, 255, 255)
    assert page.getpixel((points[6][0], 721)) == (255, 0, 0)
    credit = page.crop((1142, 544, 1488, 567))
    assert (len(credit.getcolors(credit.width * credit.height)) > 1) == cover
    buf = BytesIO()
    page.save(buf, "JPEG", quality=75)
    qr = Image.open(buf).crop((1360, 582, 1515, 738))
    decoded = cv2.QRCodeDetector().detectAndDecode(np.array(qr))[0]
    assert decoded == ("https://static.sakura-bot.cn/cover/221.png" if cover else "画师还没画完")
