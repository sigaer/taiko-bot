"""Center-only registration on the existing player plugin and QQ reply transport."""
import os
from hashlib import sha256
from pathlib import Path
import sqlite3
from types import SimpleNamespace

from nonebot import logger, on_regex
from nonebot.adapters import Event
from nonebot.exception import FinishedException
from nonebot.matcher import Matcher

from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.ledger import PublicationConflict
from taiko_bot.makina.native import NativeReader, NativeReadError
from taiko_bot.makina.qq import ROUTE, parse
from taiko_bot.makina.service import handle_text
from taiko_store.publication import PublicationError
from .authority import AuthorizedDelivery, TinfoDenied, TinfoUnavailable
from .makina_keyboard import build_keyboard


class DeliveryFailed(RuntimeError):
    pass


async def send_verified(helpers, matcher, event, text, verify, *, controls=()):
    if verify:
        matcher = AuthorizedDelivery(matcher, SimpleNamespace(verify_initial=verify), None)
    try:
        await helpers._finish_text_reply(matcher, event, text, quick_actions=False, keyboard=build_keyboard(controls))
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


def install(entry):
    matcher = on_regex(ROUTE.pattern, flags=ROUTE.flags, rule=entry.feature_on('taiko'))
    matcher._sakura_patterns = (ROUTE,)
    logger.info('Makina matcher registered in Center Player')

    @matcher.handle()
    async def makina_handle(matcher: Matcher, event: Event):
        helpers = entry.helpers
        actor = helpers._normalize_identity_key(helpers.get_identity_key(event=event))
        text = helpers.extract_plain_text(event)
        command = parse(text)
        actor_ref = sha256(actor.encode()).hexdigest()[:16]
        page = command.page_name if command else 'unparsed'
        logger.info('Makina received actor={} command={}', actor_ref, page)
        center = Path(os.getenv('TAIKO_CENTER_ROOT', '/home/sigaer/taiko'))
        userdata = Path(os.getenv('TAIKO_USERDATA_DIR') or center / 'userdata')
        state = Path(os.environ['TAIKO_MAKINA_STATE'])
        delivered = False

        async def send(message, verify=None, *, controls=()):
            nonlocal delivered
            if not delivered:
                await send_verified(helpers, matcher, event, message, verify, controls=controls)
                delivered = True
                logger.info('Makina reply acknowledged actor={} command={} buttons={}', actor_ref, page, len(controls))

        try:
            if not state.is_absolute():
                raise ValueError('Makina state must be an absolute directory')
            reader = NativeReader(entry.create_provider(), userdata, center / 'songs',
                                  os.getenv('TAIKO_R21_STATE') or None, state)
            await handle_text(actor, text, reader, GrowthEngine(state / 'growth.sqlite3'), send)
        except DeliveryFailed:
            logger.warning('Makina reply had no delivery acknowledgement')
        except NativeReadError as error:
            await send(str(error))
        except PublicationConflict:
            await send('当前成绩版本与上次记录冲突，请在原生成绩核对后重试。')
        except (TinfoDenied, TinfoUnavailable, PublicationError):
            await send('账号或成绩授权已变化，请重新查询当前绑定。')
        except (OSError, sqlite3.Error, ValueError) as error:
            logger.warning('Makina command unavailable ({})', type(error).__name__)
            await send('养成资料暂时不可用，请稍后重新查询。')

    return matcher
