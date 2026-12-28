"""Page two uses the same promotion frame and mark as the score update."""
from PIL import Image, ImageOps
from sakura_taiko_core.score.dojo import level_mark_to_icon

from ...promotion.image import render_frame

LANCZOS = Image.Resampling.LANCZOS


def dojo_page(assets, profile, grade, mark):
    layers = assets / "taiko2026"
    with Image.open(layers / "dojo.png") as template:
        page = template.convert("RGBA")

    # The PSD window is narrower than the arcade frame. Crop only the sides.
    frame = render_frame(profile, grade, mark, assets)
    with Image.open(layers / "photo-mask.png") as mask:
        photo = ImageOps.fit(frame, mask.size, method=LANCZOS)
        page.paste(photo, (182, 203), mask.getchannel("A"))

    icon = assets / "icons/dani" / f"{level_mark_to_icon(mark)}.png"
    with Image.open(icon) as source:
        stamp = source.convert("RGBA")
    stamp = ImageOps.contain(stamp.crop(stamp.getbbox()), (245, 223), LANCZOS)
    page.alpha_composite(stamp, (1306 - stamp.width // 2, 454 - stamp.height // 2))

    # Only ink the black modules of the fixed reference QR, as on the PSD stub.
    with Image.open(layers / "dojo-qr.png") as code:
        origin = (1437 - code.width // 2, 660 - code.height // 2)
        page.paste("black", origin, ImageOps.invert(code.convert("L")))
    return page
