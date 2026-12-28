"""Shared admission and invocation of the two current-account score synchronizers."""
import asyncio
import os

from da2.wahlap import enabled


def wahlap_open():
    return "TAIKO_DA2_RUN_ID" not in os.environ or enabled()


async def update_scores(identity, actor, execute, *, reserve=None, peek=None, start=None,
                        show_all=False, summary=None):
    """Use the same upstream slots for standalone and combined commands.

    The caller resolves and checks the selected owner before admission. Hiroba
    does the atomic acquire inside sync, after its own account validation.
    """
    if reserve is not None:
        if not wahlap_open():
            return dict(ok=False, reason='disabled', message='Wahlap 上游同步暂未开放，本次未更新。')
        try:
            reserved = reserve(identity)
        except Exception:
            return dict(ok=False, reason='busy', message='更新服务暂不可用，请稍后重试。')
        if not reserved:
            return dict(ok=False, reason='cooldown', message='成绩正在更新或处于 3 分钟冷却期，请稍后重试。')
    else:
        cooldown = peek(identity)
        if cooldown:
            return dict(ok=False, reason='cooldown', message=cooldown)
        await start()
    kwargs = {} if summary is None else {'summary': summary}
    return await asyncio.to_thread(execute, identity, identity_key=actor,
                                   show_all_changes=show_all, include_changes_image=summary is None, **kwargs)


async def for_makina(entry, matcher, event, actor, summary):
    """Use metadata only before the network call. Never hold a Makina score lease while updating."""
    from types import SimpleNamespace

    from taiko_bot.makina.native import NativeReadError
    from ..authority import AuthorizedDelivery
    from . import lifecycle_host as host

    selected = summary.owner
    if (actor != host._normalize_identity_key(host.get_identity_key(event=event))
            or host._is_external_bot_mentioned(event) or host._is_update_command_targeting_other_account(event)
            or selected.source == 'hiroba' and host._resolve_requested_identity_key(event)[0] != actor):
        raise NativeReadError('changed')

    def verify():
        # Each metadata read has its own deadline. The original Tinfo provider
        # expires before a slow Hiroba job finishes.
        if entry.create_provider().native_binding(actor) != selected:
            raise NativeReadError('changed')

    async def start():
        guarded = AuthorizedDelivery(matcher, SimpleNamespace(verify_initial=verify), None)
        await asyncio.wait_for(host._send_text_reply_without_finish(
            guarded, event, '开始更新 Hiroba 成绩，完成后会自动结算。'), timeout=15)

    await asyncio.to_thread(verify)
    if selected.source == 'wahlap':
        result = await update_scores(selected.player_id, actor, host._execute_taiko_update,
                                     reserve=host.try_acquire_taiko_update_slot, summary=summary)
    else:
        result = await update_scores(selected.player_id, actor, host._execute_hiroba_update,
                                     peek=host.peek_hiroba_sync_cooldown, start=start, summary=summary)
    await asyncio.to_thread(verify)
    return result


async def celebrate_makina(matcher, event, grant, result):
    from types import SimpleNamespace

    from ..authority import AuthorizedDelivery
    from ..promotion import add_celebration, send_celebration
    from .messages import send_image_reply

    await asyncio.to_thread(add_celebration, result, grant.current)
    if result.get('celebration'):
        guarded = AuthorizedDelivery(matcher, SimpleNamespace(verify_initial=grant.verify), None)
        await send_celebration(guarded, event, result['celebration'], send_image_reply)
