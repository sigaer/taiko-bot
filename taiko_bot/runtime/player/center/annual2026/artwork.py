"""Local album art, with a record sleeve for unillustrated songs."""
from PIL import Image, ImageDraw, ImageOps

from .layout import LANCZOS, _field, label_font


def cover_image(assets, sid, size):
    try:
        with Image.open(assets / "cover" / f"{sid}.png") as src:
            return ImageOps.fit(src.convert("RGBA"), (size, size), LANCZOS)
    except OSError:
        # Only played songs get a disc. Empty months retain their parked plane.
        art = Image.new("RGBA", (320, 320), "#c7e9fd")
        draw = ImageDraw.Draw(art)
        draw.ellipse((8, 8, 311, 311), fill="#285488")
        for r in (106, 119, 132, 145):
            draw.ellipse((160-r, 160-r, 159+r, 159+r), outline="#5986ad", width=2)
        draw.ellipse((70, 70, 249, 249), fill="#80dce9")
        _field(art, "♪", label_font(240), (90, 90, 140, 140), centered=True, fill="#16335c")
        return art.resize((size, size), LANCZOS)
