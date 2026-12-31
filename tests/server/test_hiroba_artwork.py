from io import BytesIO
from types import SimpleNamespace
from unittest.mock import MagicMock

from PIL import Image, ImageDraw, ImageFont
import pytest

from da2.ops.compute_worker import read_dress
from taiko_bot.runtime.player.center.hiroba.artwork import profile_art, retain_art, stored_image
from taiko_bot.runtime.player.center import draw_dress

CARD = "123456789012"
PAGE = f'''<div id="mydon_area"><img src="imgsrc_titleplate.php">
<img src="imgsrc_danlabel.php?taiko_no={CARD}"></div>'''


def png(size, color):
    out = BytesIO()
    Image.new("RGBA", size, color).save(out, "PNG")
    return out.getvalue()


def test_attachment_restricted_to_my_don_and_small_png():
    raw = png((290, 290), "yellow")
    data = {"kind": "chart", "args": [CARD, "my-don", "nickname"], "myDonBytes": len(raw)}
    assert read_dress(data, BytesIO(raw)).getpixel((20, 20)) == (255, 255, 0, 255)
    assert read_dress({}, BytesIO()) is None
    assert read_dress(data, BytesIO(b"x" * len(raw))) is None
    for invalid in ({"myDonBytes": 200000}, {"kind": "current"}, {"args": [CARD, "best", "20"]}):
        with pytest.raises(ValueError):
            read_dress({**data, **invalid}, BytesIO(raw))
    with pytest.raises(ValueError):
        read_dress(data, BytesIO(raw[:-1]))


def test_public_profile_uses_target_and_renders_both_images():
    session = MagicMock()
    response = session.get.return_value.__enter__.return_value
    response.status_code = 200
    response.iter_content.side_effect = [[png((580, 96), "red")], [png((140, 22), "blue")]]
    art = profile_art(SimpleNamespace(session=session), PAGE, CARD, public=True)
    assert set(art) == {"hirobaPlate", "hirobaDan"}
    for call in session.get.call_args_list:
        assert call.kwargs["params"] == {"taiko_no": CARD}
        assert call.kwargs["allow_redirects"] is False
    assert stored_image(art["hirobaPlate"]).size == (580, 96)
    canvas = Image.new("RGBA", (499,1600))
    data = {"profile": {"_source": "hiroba", "gameCostume": {**art, "title": "Title", "mydon_name": "Name"}}}
    draw_dress.draw_player_info(canvas, ImageDraw.Draw(canvas), data, 1, 1, ImageFont.load_default(),
                                1, (255,255,255), (0,0,0))
    colors = {color for _,color in canvas.getcolors(65536)}
    assert (255,0,0,255) in colors and (0,0,255,255) in colors


def test_missing_art_preserves_matching_plate_only_and_respects_hidden_badge():
    session = MagicMock()
    response = session.get.return_value.__enter__.return_value
    response.status_code = 200
    response.iter_content.return_value = [b'<html>login</html>']
    assert profile_art(SimpleNamespace(session=session), PAGE, CARD) == {}
    assert profile_art(SimpleNamespace(session=session), PAGE.replace(CARD,"999999999999"), CARD) == {}
    assert session.get.call_count == 3
    assert stored_image("not an image") is None
    old = {"profile": {"_source":"hiroba","userid":CARD, "gameCostume":{"title":"A","hirobaPlate":"P","hirobaDan":"D"}}}
    profile = {"userid":CARD, "gameCostume":{"title":"A"}}
    retain_art(profile, old)
    assert profile["gameCostume"] == old["profile"]["gameCostume"]
    profile["gameCostume"] = {"title":"B", "hirobaDan":None}
    retain_art(profile, old)
    assert profile["gameCostume"] == {"title":"B","hirobaDan":None}
