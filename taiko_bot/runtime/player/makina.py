"""Center-only registration on the existing player plugin and QQ reply transport."""
import os
import asyncio
import json
from contextlib import nullcontext
from functools import partial
from pathlib import Path
import sqlite3
from time import monotonic
from types import SimpleNamespace

from nonebot import logger, on_regex
from nonebot.adapters import Bot, Event
from nonebot.exception import FinishedException
from nonebot.matcher import Matcher

from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.ledger import PublicationConflict
from taiko_bot.makina.native import NativeReader, NativeReadError
from taiko_bot.makina.interaction import EXTERNAL, plan, portable
from taiko_bot.makina.qq import ROUTE, parse
from taiko_bot.makina.service import AlreadyRefused, handle_text
from taiko_bot.makina.request_slots import pooled_bot
from taiko_bot.makina.visits import LEASE, conversation_key, platform_key
from taiko_bot.makina.diagnostics import error_diagnostics
from taiko_bot.makina.reason_codes import ReasonCode
from taiko_bot.makina.presentation import copy
from taiko_bot.makina.presentation.safety import UnsafeCopy, check_visible
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.presentation.models import RenderedReply
from taiko_store.publication import PublicationError
from ..qq_images import ImageNotPublished
from ..qq_reference import capture, inbound
from taiko_bot.makina.button_metrics import measure, mark
from .authority import AuthorizedDelivery, TinfoDenied, TinfoUnavailable
from .center.messages import is_onebot_v11_event, qq_reply_address_valid
from .makina_keyboard import build_keyboard
from .makina_recipient import addressed_to_bot
from ..request_timing import phase, player_trace


class DeliveryFailed(RuntimeError):
    pass


def _plain_actions(text, controls):
    """Carry actionable parameters in the same reply when the adapter has no keyboard."""
    lines = []
    for label, command in controls:
        if not portable(command) and command not in ('makina 确认分享', 'makina 取消分享'):
            continue
        if command in EXTERNAL or command == 'makina 结算':
            if command not in text:
                lines.append(f'{label}「{command}」')
            continue
        action = parse(command)
        if not action or f'「{command}」' in text:
            continue
        # Plain navigation is in the menu. Numbers on screen can mean positions,
        # not the goal, play, memory or product number that the command requires.
        if (action.verb in ('view', 'settle', 'r2.review') and action.number is None
                and not any(part.isdecimal() for part in command.split())):
            continue
        lines.append(f'{label}「{command}」')
    result = '\n'.join(filter(None, (text, *lines)))
    check_visible(result)
    return result


async def _picture(reply, center, trace):
    font = available_font(center)
    if not pooled_bot():
        return await asyncio.to_thread(render_text_image, reply, font)

    from .render_executor import executor

    # Keep fonts and raster buffers on the two existing drawing threads.
    # Only the immutable screen and numeric timings cross this boundary.
    # The send fence stays on the host, including the text fallback.
    def draw():
        with trace.activate() if trace else nullcontext():
            return render_text_image(reply, font)

    return await executor.run(draw, timeout=LEASE / 2)


class Delivery(str):
    def __new__(cls, kind, reference):
        result = super().__new__(cls, kind)
        result.reference = reference
        return result


async def send_verified(helpers, matcher, event, text, verify, *, controls=(), image=False, reply=None, trace=None):
    if not qq_reply_address_valid(event):
        raise DeliveryFailed()
    check_visible(text, controls)
    if verify:
        matcher = AuthorizedDelivery(matcher, SimpleNamespace(verify_initial=verify), None)
    bound = reply.keyboard if reply and not is_onebot_v11_event(event) else None
    keyboard = build_keyboard(controls, issued=bound)
    if image:
        center = Path(os.getenv('TAIKO_CENTER_ROOT', '/home/sigaer/taiko'))
        reply = reply or RenderedReply(text, controls)
        started = monotonic()
        try:
            with phase("render.worker_total"):
                card = await _picture(reply, center, trace)
        except UnsafeCopy:
            raise
        except Exception as error:
            # Nothing has been sent yet, so the already-guarded text can safely take the picture's place.
            logger.warning('Makina picture unavailable, replying with text: {}', type(error).__name__)
            image = False
        finally:
            mark(render_ms=int(1000 * (monotonic() - started)))
    caption = reply.caption if image else text
    if keyboard and is_onebot_v11_event(event):
        if image and getattr(reply.screen, 'page', '') == 'share_preview':
            caption = '当前聊天可见，10 分钟内可确认或取消。'
        caption = _plain_actions(caption, controls)
    started = monotonic()
    with capture(event, keyboard) as slot:
        try:
            if image:
                try:
                    # QQ direct media would upload and then post without a chance
                    # to reauthorize between requests. Keep the keyboard on text.
                    await helpers._finish_image_reply(matcher, event, card, prefix_text=caption, quick_actions=False,
                        markdown_image_name='makina', keyboard=keyboard, allow_media=False)
                except ImageNotPublished:
                    logger.warning('Makina image cache unavailable, replying with text')
                    image, caption = False, text
            if not image:
                await helpers._finish_text_reply(matcher, event, caption, quick_actions=False, keyboard=keyboard)
        except FinishedException:
            # The existing helper calls matcher.finish only after a successful send
            # (or with the primary OneBot message). Preserve its delivery semantics.
            pass
        except (NativeReadError, TinfoDenied, TinfoUnavailable):
            raise
        except Exception as error:
            # A transport timeout can have an unknown result. Do not retry the
            # reply or record an exposure on this request.
            raise DeliveryFailed() from error
        finally:
            mark(send_ms=int(1000 * (monotonic() - started)))
    reference = slot.key if slot else ''
    mark(keyboard=int(slot is not None), indexed=int(bool(reference)), sent=1, image=int(image))
    return Delivery('image' if image else 'text', reference)


def _open_runtime(entry):
    center = Path(os.getenv('TAIKO_CENTER_ROOT', '/home/sigaer/taiko'))
    userdata = Path(os.getenv('TAIKO_USERDATA_DIR') or center / 'userdata')
    state = Path(os.environ['TAIKO_MAKINA_STATE'])
    if not state.is_absolute():
        raise ValueError('Makina state must be an absolute directory')
    reader = NativeReader(entry.create_provider(), userdata, center / 'songs',
                          os.getenv('TAIKO_R21_STATE') or None, state)
    return reader, GrowthEngine(state / 'growth.sqlite3')


def install(entry):
    matcher = on_regex(ROUTE.pattern, flags=ROUTE.flags, rule=entry.feature_on('taiko'))
    matcher._sakura_patterns = (ROUTE,)
    logger.info('Makina matcher registered in Center Player')

    @matcher.handle()
    async def makina_handle(bot: Bot, matcher: Matcher, event: Event):
        if not addressed_to_bot(bot, event):
            return
        command = parse(entry.helpers.extract_plain_text(event))
        page = command.page_name if command else 'unparsed'
        ref = inbound(event)
        channel = 'onebot' if is_onebot_v11_event(event) else ('group' if getattr(event, 'group_openid', None) else 'private')
        with measure(channel, ref), player_trace(entry.helpers.get_platform_kind(event=event), page) as trace:
            await handle(matcher, event, page, trace, bot.self_id, ref)

    async def handle(matcher, event, page, trace, bot_id, ref):
        helpers = entry.helpers
        attempted = False

        async def send_rendered(reply, verify):
            nonlocal attempted
            # An in-flight grant worker can fail while we drain it after
            # cancellation. Preserve any refusal the service must record,
            # but never send a late fallback for the cancelled request.
            if asyncio.current_task().cancelling():
                raise asyncio.CancelledError
            if attempted:
                return
            # A timeout can coincide with revocation. An exception from
            # the final authorization check cannot prove nothing reached
            # the network, so never follow it with a second reply.
            attempted = True
            # Update errors are public, fixed status cards. Private results always carry a grant fence.
            use_image = reply.card is not None and (verify is not None or page == '更新并结算')
            sent_as = await send_verified(helpers, matcher, event, reply.text, verify, controls=reply.controls,
                                          image=use_image, reply=reply, trace=trace)
            logger.info('Makina reply acknowledged command={} buttons={} format={}', page,
                        0 if is_onebot_v11_event(event) else len(reply.keyboard or plan(reply.controls)[0]), sent_as)
            return sent_as

        async def send(message, verify=None, *, controls=()):
            return await send_rendered(RenderedReply(message, controls), verify)

        async def rotate(grant, claim):
            nonlocal attempted
            from . import recommendation
            from taiko_bot.makina.button_scope import StaleButton
            if recommendation.UNIFIED is None:
                raise StaleButton()
            provider = entry.create_provider()
            private = await asyncio.to_thread(provider.prepare, actor, actor, recommendation_command=True)
            target = private.authorized_target
            if (target.actor != target.principal or target.user_id != grant.player_id
                    or target.binding_observation != grant.binding_observation):
                raise StaleButton()
            provider.verify(private)

            def reserve_once():
                nonlocal attempted
                claim()
                attempted = True

            try:
                await recommendation.unified_recommendation.handle(
                    'rotate', private, provider, matcher, event, recommendation.UNIFIED, reserve=reserve_once)
            except FinishedException:
                # A final image or status has already been sent by the recommendation matcher.
                return

        def diagnose(payload):
            logger.info('Makina diagnostics {}', json.dumps(payload, ensure_ascii=False))

        async def failure(error, code):
            mark(reject='authorization' if isinstance(error, NativeReadError) else 'error')
            logger.warning('Makina diagnostic {}',
                           json.dumps(error_diagnostics(error, code), ensure_ascii=False))
            from taiko_bot.makina.presentation.update import HELP, HOME
            if code == ReasonCode.SCORE_UNAVAILABLE:
                controls = (('更新并结算', 'makina 更新并结算'), HELP)
            elif code in (ReasonCode.UNBOUND, ReasonCode.SINGLE_ACCOUNT_REQUIRED):
                controls = (HELP,)
            else:
                controls = (HOME, HELP)
            await send(copy.feedback(code), controls=controls)

        try:
            if not qq_reply_address_valid(event):
                raise DeliveryFailed()
            actor = helpers._normalize_identity_key(helpers.get_identity_key(event=event))
            text = helpers.extract_plain_text(event)
            request = platform_key(event, actor, text)
            if not request:
                # No attributable inbound delivery means no safe replay key
                # or passive QQ reply. Numeric zero is a valid OneBot id.
                return
            logger.info('Makina received command={}', page)
            from .center.update_flow import for_makina, celebrate_makina
            await handle_text(actor, text, None, None, send, open_runtime=partial(_open_runtime, entry),
                              sync=partial(for_makina, entry, matcher, event, actor),
                              celebrate=partial(celebrate_makina, matcher, event),
                              diagnose=diagnose, send_rendered=send_rendered, request_key=request,
                              conversation=conversation_key(event, actor), bot_id=bot_id, rotate=rotate, reference=ref,
                              qq_buttons=not is_onebot_v11_event(event))
        except DeliveryFailed:
            mark(unknown=1)
            logger.warning('Makina reply had no delivery acknowledgement')
        except AlreadyRefused:
            return
        except NativeReadError as error:
            await failure(error, copy.NATIVE_ERRORS.get(error.code, ReasonCode.TEMPORARILY_UNAVAILABLE))
        except PublicationConflict as error:
            await failure(error, ReasonCode.PUBLICATION_CONFLICT)
        except (TinfoDenied, TinfoUnavailable, PublicationError) as error:
            await failure(error, ReasonCode.AUTHORIZATION_CHANGED)
        except (OSError, sqlite3.Error, ValueError) as error:
            await failure(error, ReasonCode.TEMPORARILY_UNAVAILABLE)
        except Exception as error:
            await failure(error, ReasonCode.TEMPORARILY_UNAVAILABLE)

    return matcher
