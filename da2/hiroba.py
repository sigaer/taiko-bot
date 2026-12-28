"""Native Hiroba binding and score acquisition using the active PG run."""
from hashlib import sha256
import json
import os
from pathlib import Path

from taiko_bot.runtime.player.center.hiroba.completeness import IncompleteScores

from . import runtime
from .ops.hiroba_vault import transform
from .runtime_score_binding import _lock


def live_bot():
    return (os.getenv("TAIKO_DA2_MODE") == "production" and os.getenv("TAIKO_DA2_SERVICE") == "bot"
            and os.getenv("TAIKO_MESSAGE_MODE") == "live" and "TAIKO_DA2_WRITE_TRIAL" not in os.environ)


def key():
    if not live_bot():
        raise RuntimeError("Hiroba requires the native Bot service")
    value = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "taiko-hiroba-key").read_bytes()
    if len(value) != 32:
        raise ValueError("Invalid Hiroba key")
    return value


def owner(identity):
    with runtime.session("principal", readonly=True) as cur:
        cur.execute("SELECT configured_by_qq FROM principal.web_hiroba_credentials WHERE taiko_no=%s",
                    (identity,))
        row = cur.fetchone()
    return row[0] if row else None


def _envelope(cur, actor, identity):
    cur.execute("SELECT ref,blob FROM principal.bot_hiroba(%s,%s)", (actor, identity))
    return cur.fetchone()


def _decode(identity, envelope):
    from taiko_bot.runtime.player.center.hiroba.credentials import decrypt_password
    from taiko_bot.runtime.player.center.hiroba.native_binding import NativeHirobaCredentialUnavailable

    if not envelope:
        return None
    try:
        ref, data = envelope
        doc = json.loads(transform("decrypt", ref, bytes(data)))
        if str(doc["taiko_no"]) != identity or not doc["email"]:
            raise ValueError("Unexpected card")
        return doc["email"], decrypt_password(doc["password_enc"])
    except Exception:
        raise NativeHirobaCredentialUnavailable() from None


def public_login(identity):
    # PG permits only the configured public service account without an actor.
    with runtime.session("principal", readonly=True) as cur:
        envelope = _envelope(cur, None, identity)
    return _decode(identity, envelope)


def seal_credentials(identities, email, encrypted):
    sealed = {}
    for card in identities:
        doc = json.dumps(dict(taiko_no=card, email=email, password_enc=encrypted)).encode()
        ref = "da2-hiroba-" + sha256(doc).hexdigest()
        sealed[card] = (ref, transform("encrypt", ref, doc))
    return sealed


def bind(actor, identities, email, encrypted):
    from taiko_bot.runtime.player.center.bot_binding_mutation import _read, _apply
    from taiko_bot.runtime.player.center.hiroba.native_binding import NativeHirobaBinding, NativeHirobaDenied

    sealed = seal_credentials(identities, email, encrypted)
    with runtime.session("principal") as cur:
        _lock(cur, actor)
        rows, virtual = _read(cur, actor)
        if len({row.identity for row in rows} | set(identities)) > 128:
            raise NativeHirobaDenied()
        for card in identities:
            _apply(cur, actor, rows, virtual, "upsert", card, "hiroba", False, postgres=True)
            rows, virtual = _read(cur, actor)
        for card in sorted(identities):
            cur.execute("SELECT principal.store_bot_hiroba(%s,%s,%s,%s)", (actor, card, *sealed[card]))
        preferred = next(i for i, row in enumerate(rows, 1) if row.identity == identities[0])
        result = _apply(cur, actor, rows, virtual, "switch", preferred, None, False, postgres=True)
        return NativeHirobaBinding(identities, result.entry)


def begin(repo):
    actor, current_only = repo.hiroba_actor
    repo._check_access(True)
    repo.cursor.execute("SELECT score.admit_hiroba(%s,%s,%s)", (actor, repo.identity, current_only))
    kind, = repo.cursor.fetchone()
    repo.activate(kind)


def _authorization(actor, identity, current_only):
    from taiko_bot.runtime.player.center.bot_binding_mutation import _read
    from taiko_bot.runtime.player.center.hiroba.native_binding import NativeHirobaDenied

    with runtime.session("principal", readonly=True) as cur:
        rows, virtual = _read(cur, actor, locked=False)
        card = next((row for row in rows if row.identity == identity and row.source == "hiroba"), None)
        if card is None or (current_only and (virtual or not card.current)):
            raise NativeHirobaDenied()
        envelope = _envelope(cur, actor, identity)
        return (card, envelope[0] if envelope else None), envelope


def fetch(identity, credentials):
    """Collect a verified card and preserve its optional observation callback."""
    from taiko_bot.runtime.player.center.hiroba.sync import sync_bound_hiroba_userdata
    from taiko_store import PublicationError

    result = None

    def collect(card, data, *, source, on_commit=None):
        nonlocal result
        if (result is not None or source != "hiroba" or card != identity
                or str(data["profile"]["userid"]) != identity):
            raise PublicationError("Hiroba source mismatch")
        result = data, on_commit

    email, password = credentials or (None, None)
    actual = sync_bound_hiroba_userdata(identity, email=email, password=password, publish=collect)
    if actual != identity or not result:
        raise PublicationError("Missing Hiroba observation")
    return result


def synchronize(actor, identity, root, current_only, include_image, show_all, progress, sync, render, summary=None):
    """Acquire outside the transaction and prove the same card again under Source EX."""
    from taiko_bot.runtime.player.center.hiroba.native_binding import NativeHirobaDenied, NativeHirobaUnavailable
    from taiko_bot.runtime.player.center.hiroba.sync import sync_bound_hiroba_userdata
    from taiko_bot.runtime.player.center.source_mutation import AuthorizedPublicationStore
    from taiko_bot.runtime.player.center.update_comparison import capture_previous_userdata, changes_image
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata

    expected, envelope = _authorization(actor, identity, current_only)
    route = "personal" if envelope else "public"
    channel = "qq" if actor.startswith("qq_official:") else "onebot"
    print("hiroba sync begin", channel, route, flush=True)
    email, password = _decode(identity, envelope) or (None, None)
    store = AuthorizedPublicationStore(root, identity)
    store.repository.hiroba_actor = (actor, current_only)
    with runtime.session("score", readonly=True) as cur:
        digest = store.repository.current_digest(cur)
    image = None
    committed = False

    def publish(card, data, *, source, on_commit=None):
        nonlocal committed, image
        if committed or source != "hiroba" or card != identity or str(data["profile"]["userid"]) != identity:
            raise NativeHirobaDenied()

        def prove():
            store._require_lock(write=True)
            if _authorization(actor, identity, current_only)[0] != expected:
                raise NativeHirobaDenied()

        with store.exclusive():
            store.authorize = prove
            prove()
            store.repository.check_observation(digest)
            previous = capture_previous_userdata(store) if include_image or summary is not None else None
            save_userdata(card, data, source=source, publication_store=store, on_commit=on_commit)
            prove()
            current = store.reader().decoded() if include_image or summary is not None else None
            if summary is not None:
                summary.capture(store, previous, current)
                summary.public_fallback = route == "public_after_otp"
        committed = True
        print("hiroba sync committed", channel, route, flush=True)
        if include_image:
            image = changes_image(identity, show_all, previous, render=render, current_userdata=current)
            if _authorization(actor, identity, current_only)[0] != expected:
                raise NativeHirobaDenied()

    def public_after_otp():
        nonlocal route
        route = "public_after_otp"

    try:
        if sync is None:
            from contextlib import nullcontext
            from taiko_bot.runtime.player.center.hiroba.cooldown import reserved_account
            with reserved_account(identity) if current_only else nullcontext() as cooldown:
                if cooldown:
                    return dict(ok=False, reason='cooldown', message=cooldown, image=None)
                sync_bound_hiroba_userdata(identity, email=email, password=password, progress=progress,
                                           publish=publish, on_otp=public_after_otp)
        else:
            sync(identity, email=email, password=password, progress=progress, publish=publish)
    except IncompleteScores:
        raise IncompleteScores(first=digest is None) from None
    if not committed:
        raise NativeHirobaUnavailable()
    message = "Hiroba 更新成功！"
    if route == "public_after_otp":
        message += " 个人登录需要本人验证，本次同步了公开成绩。"
    if include_image and image is None:
        message += " 成绩变化图生成失败，请检查曲库和图片资源。"
    return {"ok": True, "message": message, "image": image}
