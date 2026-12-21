"""Recommendation entry in the existing player plugin, for both host profiles."""
import asyncio
import os
import re
import sqlite3
from importlib import import_module
from types import SimpleNamespace

from nonebot import on_regex, logger
from nonebot.adapters import Event
from nonebot.matcher import Matcher
from taiko_application.commands import CommandContext, CommandResult
from taiko_application.commands.recommendation import (
    PreparedRecommendationCommand, execute_recommendation, prepare_recommendation,
)
from taiko_application.private_input import thaw
from . import dimension_rec, entry
from ..request_timing import label, phase, player_trace

PROFILE = entry.profile()
UNIFIED = None
if PROFILE == 'center' and os.getenv('TAIKO_R21_STATE'):
    from . import unified_recommendation
    UNIFIED = unified_recommendation.install()

ALIASES = 'taikorec|推荐歌曲|歌曲推荐' if PROFILE == 'center' else 'taikorec|推荐歌曲'
taikorec = on_regex(rf'^(?:{ALIASES}).*$', flags=re.IGNORECASE,
                    rule=entry.feature_on('taiko'))


def support():
    return import_module(f'.{PROFILE}.recommendation_support.score_calculator', __package__)


def parse(text):
    pattern = re.compile(rf'^(?:{ALIASES})\s*(.*)$', re.IGNORECASE)
    match = pattern.match(text.strip())
    versioned = dimension_rec.parse_v2(match[1]) if match else None
    if versioned is not None:
        return versioned
    aliases = import_module(f'.{PROFILE}.recommendation_support.aliases', __package__)
    # Target parsing is Core-owned, matching the frozen host profile.
    target = import_module('sakura_taiko_core.recommendation.' + PROFILE)
    ports = SimpleNamespace(DIM_MAP=aliases.DIM_MAP,
        TAIKOREC_COMMAND_EXTRACT_RE=pattern,
        parse_target_recommendation_request=target.parse_target_recommendation_request,
        target_recommendation_displays=target.target_recommendation_displays)
    return prepare_recommendation(CommandContext(text=text, profile=PROFILE), ports)


def _page(request):
    """The kind of a parsed request, for the timing line."""
    if isinstance(request, CommandResult):
        return 'reply'
    target = getattr(request, 'target_key', None)
    if target:
        return f'target:{target}'
    return 'dimension' if isinstance(request, dimension_rec.DimensionRequest) else 'ordinary'


def prepare_result(request, private, provider):
    """All calculation/presentation acquisition happens in the host, before execute."""
    if isinstance(request, CommandResult):
        return PreparedRecommendationCommand(request)
    current = thaw(private.current)
    module = support()
    try:
        with phase('recommendation.calculation'):
            if private.current_failure:
                error = private.current_failure
                raise (FileNotFoundError(error.message) if error.missing else ValueError(error.message))
            if request.target_key:
                target = import_module(f'.{PROFILE}.recommendation_support.target_recommend', __package__)
                result = target.compute_target_recommendations_from_userdata(current, request.target_key,
                                                                              star_filter=request.star_filter)
            elif isinstance(request, dimension_rec.DimensionRequest):
                result = dimension_rec.recommend(current['songs'], request, PROFILE)
                if result.empty_reason is not None:
                    message = dimension_rec.empty_message(result.empty_reason, request.dimension)
                    return PreparedRecommendationCommand(request, target_message=message)
                rows = result.rows
            else:
                rows = module.compute_recommendations_from_records(current['songs'],
                    best_key=request.basis, limit=request.limit)
    except FileNotFoundError:
        hint = getattr(provider, 'recommendation_missing_hint', '您还未上传数据哦~请先发送“taikoupdate”进行上传')
        return PreparedRecommendationCommand(request, failure='missing', missing_hint=hint)
    except Exception as error:
        logger.warning("Recommendation calculation failed: {}", type(error).__name__)
        return PreparedRecommendationCommand(request, failure='calculation')
    if request.target_key and not result.is_enough:
        return PreparedRecommendationCommand(request, target_message='暂时没有合适的目标')
    with phase('recommendation.render'):
        if request.target_key:
            renderer = import_module(f'.{PROFILE}.recommendation_support.target_render', __package__)
            image = renderer.render_target_recommendation_image_bytes(
                user_id=private.authorized_target.user_id, userdata=current,
                target_display=result.target_display, rows=result.rows,
                font_path='assets/fonts/DDFont.ttf')
        else:
            kwargs = dict(title='以下是可供参考的推荐歌曲',
                          subtitle=f'维度：{request.dimension}  数量：{request.limit}',
                          font_path='assets/fonts/DDFont.ttf')
            if isinstance(request, dimension_rec.DimensionRequest):
                kwargs['subtitle'] = f'{request.dimension} · {len(rows)} 首'
                if PROFILE == 'client':
                    kwargs['legend_text'] = '按你的游玩表现挑选，适合继续练习。'
            if PROFILE == 'center':
                kwargs.update(userdata=current, user_id=private.authorized_target.user_id)
            if isinstance(request, dimension_rec.OverallRatingRequest):
                kwargs['overall'] = True
            image = module.generate_recommend_image(rows, **kwargs)
    if hasattr(image, 'getvalue'):
        image = image.getvalue()
    return PreparedRecommendationCommand(request, image=image)


@taikorec.handle()
async def taikorec_handle(matcher: Matcher, event: Event):
    text = extract_command_text(event)
    unified_request = (unified_recommendation.parse_request(text, ALIASES)
                       if UNIFIED is not None else None)
    if UNIFIED is None:
        return await _handle(matcher, event, None)
    platform = entry.helpers.get_platform_kind(event=event)
    if unified_request is not None:
        with player_trace(platform, 'rotate' if unified_request == 'rotate' else 'recommendation', journal=True):
            return await _handle(matcher, event, unified_request)
    # Target, dimension and plain requests: named in _handle once parsed.
    with player_trace(platform, 'legacy', journal=True):
        return await _handle(matcher, event, None)


def extract_command_text(event):
    text = entry.helpers.extract_plain_text(event)
    if PROFILE != 'center':
        return text
    from .center import account_selector
    match = re.match(rf'^(?:{ALIASES})\s*(.*)$', text, re.I)
    if match is None:
        return text
    slot, rest = account_selector.take_account_argument(match.group(1))
    if slot is None:
        return text
    cleaned = text[:match.start(1)] + rest
    account_selector.set_slot(event, slot)
    account_selector.set_cleaned_text(event, cleaned)
    return cleaned


async def _handle(matcher, event, unified_request):
    actor = entry.helpers._normalize_identity_key(entry.helpers.get_identity_key(event=event))
    principal, _ = entry.helpers._resolve_requested_identity_key(event)
    provider = entry.create_provider()
    try:
        if unified_request is None:
            with phase('recommendation.authorized_scores'):
                private = provider.prepare(actor, principal)
        else:
            with phase('recommendation.authorized_scores'):
                held_check = unified_recommendation.has_held_sheet if unified_request == 'query' else None
                private = await asyncio.to_thread(provider.prepare, actor, principal, recommendation_command=True,
                                                  held_recommendation=held_check)
    except entry.TinfoDenied as error:
        if error.status == 404:
            await entry.helpers._finish_text_reply(matcher, event, entry.helpers._taiko_bind_usage_message(event))
        await entry.helpers._finish_text_reply(matcher, event, '查不到呢，可能不给看哦~')
    except Exception as error:
        accepted = (entry.MergedBindError, entry.TinfoUnavailable) if PROFILE == 'center' else (entry.UserdataProviderError, entry.TinfoUnavailable)
        if not isinstance(error, accepted):
            raise
        try:
            provider.verify_initial()
            await entry.helpers._finish_text_reply(entry.AuthorizedDelivery(matcher, provider, None), event, str(error))
        except (entry.TinfoDenied, entry.TinfoUnavailable):
            await entry.helpers._finish_text_reply(matcher, event, '查不到呢，可能不给看哦~')
    try:
        provider.verify(private)
        delivery = entry.AuthorizedDelivery(matcher, provider, private)
        text = entry.helpers.extract_plain_text(event)
        from taiko_bot.portfolio.bot import configured_request, handle as portfolio_reply
        if unified_request is not None:
            await unified_recommendation.handle(unified_request, private, provider, matcher, event, UNIFIED)
            return
        portfolio = configured_request(text, ALIASES, PROFILE) if UNIFIED is None else None
        if portfolio is not None:
            label('portfolio')
            request, location = portfolio
            targets = import_module('.center.recommendation_support.target_recommend', __package__)
            message = portfolio_reply(request, private, thaw(private.current), targets.BASE/'songs',
                                      lambda: provider.verify(private), location)
            provider.verify(private)
            await entry.helpers._finish_text_reply(delivery, event, message)
            return
        pilot_tail = re.match(rf'^(?:{ALIASES})\s+(试点(?:\s|$).*|反馈(?:\s|$).*)$', text, re.IGNORECASE)
        if pilot_tail:
            label('pilot')
            from functools import partial
            from taiko_bot.recommendation_pilot.host import handle, threaded
            try:
                if private.current_failure:
                    message = '暂无可用成绩，请先更新成绩后再使用试点。'
                else:
                    call = partial(handle, pilot_tail.group(1), actor=actor,
                        principal=private.authorized_target.user_id,
                        current=thaw(private.current), profile=PROFILE,
                        verify=lambda: provider.verify(private))
                    # The V2 pilot recomputes the Top20 for every chart on the shelf.
                    message = await asyncio.to_thread(call) if threaded(pilot_tail.group(1)) else call()
            except (OSError, ValueError, TypeError, sqlite3.Error) as error:
                logger.warning('Recommendation pilot failed: {}', type(error).__name__)
                message = '试点暂不可用，请使用原推荐命令。'
            provider.verify(private)
            await entry.helpers._finish_text_reply(delivery, event, message)
            return
        if PROFILE == 'client':
            from taiko_bot.public_data import ensure_asset_resource_available
            from taiko_bot.settings import get_settings
            ok, message = ensure_asset_resource_available(('core-assets',), get_settings())
            if not ok:
                await entry.helpers._finish_text_reply(delivery, event, message)
        request = parse(entry.helpers.extract_plain_text(event))
        label(_page(request))
        if PROFILE == "center" and isinstance(request, dimension_rec.DimensionRequest):
            prepared = await asyncio.to_thread(prepare_result, request, private, provider)
        else:
            prepared = prepare_result(request, private, provider)
        result = execute_recommendation(prepared)
        provider.verify(private)
        await entry.deliver(delivery, event, result)
    except (entry.TinfoDenied, entry.TinfoUnavailable):
        await entry.helpers._finish_text_reply(matcher, event, '授权已失效，请重新查询。' if PROFILE == 'client' else '查不到呢，可能不给看哦~')
