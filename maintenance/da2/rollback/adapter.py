"""Only a generic, correctly addressed maintenance notice during a 0.51.1 rollback."""
import asyncio
import os
from pathlib import Path

from nonebot import logger, on_regex
from nonebot.adapters import Bot, Event

from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.qq import ROUTE
from taiko_bot.makina.request_identity import platform_key
from taiko_bot.makina.service import handle_text
from .center.qq_address import qq_reply_address_valid
from .makina_recipient import addressed_to_bot


def install(entry):
    matcher = on_regex(ROUTE.pattern, flags=ROUTE.flags, rule=entry.feature_on('taiko'))
    matcher._sakura_patterns = (ROUTE,)

    @matcher.handle()
    async def maintenance(bot: Bot, event: Event):
        async def notify(message, _verify):
            # Claim the refusal before checking the address. Even if an
            # adapter repairs the envelope later, never replay a purchase.
            if addressed_to_bot(bot, event) and qq_reply_address_valid(event):
                await bot.send(event, message=message)

        try:
            helpers = entry.helpers
            actor = helpers._normalize_identity_key(helpers.get_identity_key(event=event))
            text = helpers.extract_plain_text(event)
            request = platform_key(event, actor, text)
            if not request:
                return
            state = Path(os.environ['TAIKO_MAKINA_STATE'])
            if not state.is_absolute():
                raise ValueError('Makina state must be an absolute directory')
            engine = GrowthEngine(state / 'growth.sqlite3')
            await handle_text(actor, text, None, engine, notify, request_key=request)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            # An ambiguous send must not fall back to a second transport.
            logger.warning('Makina maintenance notice unavailable: {}', type(error).__name__)

    return matcher
