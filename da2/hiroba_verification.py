"""Attest the temporary Donder name through the service's public reader.

The browser can only request a check of its own live challenge. Neither the
nickname to match nor the public title is accepted from the browser.
"""
import re
import threading
import time

from . import runtime
from .bot_proxy import Denied

_lock = threading.Lock()
_client = None
_expires = 0.0
_retry_after = 0.0


def _check(actor, card, verification, name=None, title=None):
    with runtime.session("principal") as cur:
        cur.execute("SELECT identity.observe_hiroba_binding(%s,%s,%s,%s,%s,%s)",
                    (actor["userId"], actor["session"], card, verification, name, title))
        return cur.fetchone()[0] is True


def _public_profile(card):
    from taiko_bot.runtime.player.center.hiroba.client import HirobaProfilePrivateError, HirobaSessionExpiredError
    from taiko_bot.runtime.player.center.hiroba.parser import parse_profile
    from taiko_bot.runtime.player.center.hiroba.service import login_hiroba_service_client

    # Reuse only the public reader. Serial access avoids concurrent changes to
    # its cookie jar. No personal login or binding credentials are consulted.
    global _client, _expires, _retry_after
    if not _lock.acquire(timeout=3):
        raise Denied(429, "hiroba-busy")
    try:
        now = time.monotonic()
        if now < _retry_after:
            raise Denied(503, "hiroba-unavailable")
        if not _client or now >= _expires:
            _client = None
            try:
                _client = login_hiroba_service_client(timeout=15)
            except Exception:
                _retry_after = time.monotonic() + 60
                raise Denied(503, "hiroba-unavailable") from None
            _expires = time.monotonic() + 600
        try:
            html = _client.fetch_public_profile(card)
        except HirobaProfilePrivateError:
            raise Denied(409, "hiroba-private") from None
        except HirobaSessionExpiredError:
            _client = None
            raise Denied(503, "hiroba-unavailable") from None
        return parse_profile(html)
    finally:
        _lock.release()


def verify(actor, body):
    if (not isinstance(actor, dict) or actor.get("tokenId") is not None
            or type(actor.get("userId")) is not int or actor["userId"] <= 0
            or not re.fullmatch("[0-9a-f]{64}", str(actor.get("session") or ""))
            or not isinstance(body, dict) or set(body) != {"taikoId", "verificationId"}
            or not isinstance(body["taikoId"], str) or not re.fullmatch("[0-9]{12}", body["taikoId"])
            or not body["taikoId"].strip("0")
            or type(body["verificationId"]) is not int or body["verificationId"] <= 0):
        raise Denied()
    card, verification = body["taikoId"], body["verificationId"]
    if not _check(actor, card, verification):
        raise Denied(409, "hiroba-changed")
    try:
        profile = _public_profile(card)
    except Denied:
        raise
    except Exception:
        raise Denied(503, "hiroba-unavailable") from None
    if profile.taiko_no != card or not profile.nickname:
        raise Denied(409, "hiroba-wrong-card")
    title = str(profile.title or "").strip()
    if title == profile.nickname:  # The parser may fall back to the first nonempty line.
        title = ""
    if not _check(actor, card, verification, profile.nickname.strip(), title):
        raise Denied(409, "hiroba-name-mismatch")
    return {"title": title, "titleplateId": 0}
