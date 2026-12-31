"""Hiroba card images. No session material or source URLs enter score storage."""
import base64
from io import BytesIO
import re
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
from PIL import Image
from requests import RequestException

from .client import HIROBA_ORIGIN

MAX_BYTES = 192 * 1024


def decode_image(raw, *, dress=False, stored=False):
    if not raw or len(raw) > MAX_BYTES:
        return None
    try:
        formats = ("PNG",) if dress or stored else ("PNG", "JPEG", "GIF", "WEBP")
        with Image.open(BytesIO(raw), formats=formats) as image:
            if dress:
                if image.size != (290, 290):
                    return None
            elif not (16 <= image.width <= 1024 and 8 <= image.height <= 320):
                return None
            result = image.convert("RGBA")
            result.info.clear()
            return result if result.getbbox() else None
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        return None


def stored_image(value):
    if not isinstance(value, str) or len(value) > MAX_BYTES * 4 // 3:
        return None
    try:
        return decode_image(base64.b64decode(value, validate=True), stored=True)
    except ValueError:
        return None


def _fetch(session, path, query):
    with session.get(HIROBA_ORIGIN + path, params=query, timeout=(3, 5),
                     stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            return None
        raw = bytearray()
        for chunk in response.iter_content(16384):
            raw.extend(chunk)
            if len(raw) > MAX_BYTES:
                return None
    image = decode_image(raw)
    if image is not None:
        buf = BytesIO()
        image.save(buf, "PNG")
        if buf.tell() <= MAX_BYTES:
            return base64.b64encode(buf.getvalue()).decode("ascii")
    return None


def profile_art(client, html, card, *, public=False):
    if not re.fullmatch(r"[0-9]{10,14}", card) or not hasattr(client, "session"):
        return {}
    area = BeautifulSoup(html, "html.parser").select_one("#mydon_area")
    if not area:
        return {}
    result = {}
    for name, endpoint in (("hirobaPlate", "imgsrc_titleplate.php"), ("hirobaDan", "imgsrc_danlabel.php")):
        tag = area.select_one(f'img[src*="{endpoint}"]')
        if not tag:
            if name == "hirobaDan" and area.select_one('img[src*="imgsrc_titleplate.php"]'):
                result[name] = None  # Badge explicitly absent on this card.
            continue
        try:
            link = urlsplit(tag["src"])
            if link.path not in (endpoint, "/" + endpoint):
                continue
            target = parse_qs(link.query).get("taiko_no")
            if target and target != [card]:
                continue
            # Never request the service account's own plate for a public player.
            query = {"taiko_no": card} if public or target or name == "hirobaDan" else {}
            image = _fetch(client.session, "/" + endpoint, query)
            if image:
                result[name] = image
        except (RequestException, OSError, ValueError):
            continue
    return result


def retain_art(profile, previous):
    """Retain only matching artwork on a transient image error."""
    costume = profile.get("gameCostume") or {}
    old = (previous or {}).get("profile") or {}
    if old.get("_source") != "hiroba" or old.get("userid") != profile.get("userid"):
        return
    before = old.get("gameCostume") or {}
    if before.get("title") == costume.get("title") and before.get("hirobaPlate"):
        costume.setdefault("hirobaPlate", before["hirobaPlate"])
    if before.get("hirobaDan"):
        costume.setdefault("hirobaDan", before["hirobaDan"])
