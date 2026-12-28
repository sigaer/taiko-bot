from __future__ import annotations


import re
from da2.wahlap import UpstreamError
import os

import threading

from .bot_binding_authority import normalize_bot_principal

from .bot_binding_mutation import _read, principal_lock_name

from ..promotion import add_celebration
from .source_mutation import AuthorizedPublicationStore
from .update_comparison import capture_previous_userdata, changes_image, dan_promotion

_admission = threading.BoundedSemaphore(2)


class NativeWahlapDenied(ValueError):
    def __init__(self):
        super().__init__("请使用自己的当前国服实账号更新。")


class NativeWahlapUnavailable(RuntimeError):
    def __init__(self):
        super().__init__("更新暂不可用，请稍后重试。")


def update_native_wahlap(
    principal,
    identity,
    *,
    connection_factory,
    userdata_root,
    include_image=True,
    show_all=False,
    sync=None,
    render=None,
    summary=None,
):
    if (
        not isinstance(principal, str)
        or principal != principal.strip()
        or not isinstance(identity, str)
        or not re.fullmatch(r"[0-9]{1,25}", identity)
        or re.fullmatch(r"98[0-9]{16}", identity)
        or type(include_image) is not bool
        or type(show_all) is not bool
    ):
        raise NativeWahlapDenied()
    try:
        principal = normalize_bot_principal(principal)
    except Exception:
        raise NativeWahlapDenied() from None
    if not _admission.acquire(timeout=30):
        raise NativeWahlapUnavailable()
    connection = cursor = None
    try:
        if "TAIKO_DA2_RUN_ID" in os.environ:
            from da2.runtime_score_binding import authorize_native, current_wahlap
            from da2 import runtime, wahlap

            store = AuthorizedPublicationStore(userdata_root, identity)
            if wahlap.enabled():
                store.repository.wahlap_actor = principal
            if sync is None or include_image:
                with runtime.session("score", readonly=True) as cur:
                    expected = current_wahlap(cur, principal, identity)
                    if sync is None:
                        digest = store.repository.current_digest(cur)
            if sync is None:
                from .userdata_storage import save_userdata
                from taiko_bot.services.sync_dispatch_server import RequestError
                try:
                    data = wahlap.fetch_for_bot(identity)
                except RequestError as exc:
                    raise UpstreamError("未找到该鼓众 ID 的成绩。" if exc.status == 404
                                        else "鼓众上游暂时不可用，本次未更新。") from None

                def sync(card, *, publication_store):
                    if current_wahlap(store.repository.cursor, principal, card) != expected:
                        raise NativeWahlapDenied()
                    store.repository.check_observation(digest)
                    save_userdata(card, data, source="wahlap", publication_store=publication_store)
                    return 0
            with store.exclusive():
                prove = authorize_native(store, principal)
                result, previous, current = _acquire(store, prove, sync)
                if result["ok"] and summary is not None:
                    summary.capture(store, previous, current)
                if not result["ok"] and store.repository.wahlap_actor:
                    raise UpstreamError(result["message"])
            if result["ok"] and include_image:
                _add_image(result, identity, show_all, previous, current, render)
                with runtime.session("score", readonly=True) as cur:
                    if current_wahlap(cur, principal, identity) != expected:
                        raise NativeWahlapDenied()
            return result
        connection = connection_factory()
        cursor = connection.cursor()
        rows, virtual = _read(cursor, principal, locked=False)
        selected = next((row for row in rows if row.current), rows[0] if rows else None)
        if virtual or selected is None or selected.identity != identity or selected.source != "wahlap":
            raise NativeWahlapDenied()
        expected = selected
        connection.commit()
        store = AuthorizedPublicationStore(userdata_root, identity)
        with store.exclusive():
            cursor.execute("SELECT GET_LOCK(%s,5)", (principal_lock_name(principal),))
            if cursor.fetchone() != (1,):
                raise NativeWahlapUnavailable()
            connection.begin()

            def prove():
                store._require_lock(write=True)
                actual, active_virtual = _read(cursor, principal)
                current = next((row for row in actual if row.current), actual[0] if actual else None)
                if active_virtual or current != expected:
                    raise NativeWahlapDenied()

            response, previous, current = _acquire(store, prove, sync)
            if response["ok"] and summary is not None:
                summary.capture(store, previous, current)
            if response["ok"] and include_image:
                _add_image(response, identity, show_all, previous, current, render, score_view=store.reader())
                prove()
            connection.commit()
            store._require_lock(write=True)
            return response
    except Exception as error:
        if connection is not None:
            try:
                connection.rollback()
            except Exception:
                pass
        if isinstance(error, UpstreamError):
            raise
        if isinstance(error, NativeWahlapDenied):
            raise
        if "TAIKO_DA2_RUN_ID" in os.environ:
            import traceback
            frames = traceback.extract_tb(error.__traceback__)[-5:]
            print("wahlap failed", type(error).__name__,
                  [(os.path.basename(f.filename), f.lineno) for f in frames])
        raise NativeWahlapUnavailable() from None
    finally:
        if cursor is not None:
            try:
                cursor.execute("SELECT RELEASE_LOCK(%s)", (principal_lock_name(principal),))
            except Exception:
                pass
            try:
                cursor.close()
            except Exception:
                pass
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass
        _admission.release()


def _add_image(result, identity, show_all, previous, current, render, *, score_view=None):
    add_celebration(result, current)
    scores = {"score_view": score_view} if score_view is not None else {"current_userdata": current}
    result["image"] = changes_image(identity, show_all, previous, render=render, **scores)
    if result["image"] is None:
        result["message"] += " 成绩变化图生成失败，请检查曲库和图片资源。"


def _acquire(store, prove, sync):
    identity = store.identity
    store.authorize = prove
    prove()
    previous = capture_previous_userdata(store)
    if sync is None:
        from .update_user import getUserData

        sync = getUserData
    result = sync(identity, publication_store=store)
    prove()
    if type(result) is not int or result not in (0, -1, 404):
        raise NativeWahlapUnavailable()
    current = store.reader().decoded() if result == 0 else None
    promotion = dan_promotion(previous, current) if result == 0 else None
    prove()
    messages = {0: "更新成功！", -1: "更新失败，怎么回事呢？", 404: "请确认绑定鼓众ID是否正确？"}
    response = {"ok": result == 0, "message": messages[result], "image": None}
    if promotion:
        response["danPromotion"] = promotion
    return response, previous, current
