"""Personal displays consume authorized values; SQL stays in the Host."""
import re
from importlib import import_module
from nonebot import on_fullmatch, on_message, on_regex
from nonebot.adapters import Event
from nonebot.matcher import Matcher
from nonebot.rule import Rule
from taiko_application.private_input import thaw
from . import entry

PROFILE = entry.profile()
_metric = import_module(f'.{PROFILE}.display_support.metric', __package__)
_MY_DON_COMMAND = re.compile(r'^我的小咚(?:\s+(?P<args>.*))?$')
_TCLOUD_COMMAND = re.compile(r'^(?:tcloud|太鼓词云|词云)(?:\s+(?P<args>.*))?$', re.I)
_METRIC_PREFIX = r'^(太鼓|我的)\s*'


def _account_selector():
    from .center import account_selector
    return account_selector


def _take_account_argument(args):
    if PROFILE != 'center':
        return None, args
    return _account_selector().take_account_argument(args)


def parse_my_don_text(text):
    match = _MY_DON_COMMAND.fullmatch(str(text or '').strip())
    if match is None:
        return False, None
    slot, rest = _take_account_argument(match.group('args') or '')
    if rest.strip():
        return False, None
    return True, slot


def parse_tcloud_text(text):
    text = str(text or '').strip()
    if text.startswith('/'):
        text = text[1:].lstrip()
    match = _TCLOUD_COMMAND.fullmatch(text)
    if match is None:
        return False, None
    slot, rest = _take_account_argument(match.group('args') or '')
    if rest.strip():
        return False, None
    return True, slot


METRIC_QUERY_PATTERN = _metric.SONG_METRIC_QUERY_PATTERN
if PROFILE == 'center' and METRIC_QUERY_PATTERN.startswith(_METRIC_PREFIX):
    METRIC_QUERY_PATTERN = (
        r'^(太鼓|我的)(?:\s+[uU](?:0|[1-9]\d*))?\s*'
        + METRIC_QUERY_PATTERN[len(_METRIC_PREFIX):]
    )


def parse_song_metric_text(text):
    text = str(text or '').strip()
    if PROFILE != 'center':
        return None, text
    match = re.match(_METRIC_PREFIX, text, re.I)
    if match is None:
        return None, text
    slot, rest = _account_selector().take_account_argument(text[match.end():])
    if slot is None:
        return None, text
    cleaned = match.group(1) + ' ' + rest.strip()
    if re.fullmatch(_metric.SONG_METRIC_QUERY_PATTERN, cleaned, re.I) is None:
        return None, text
    return slot, cleaned


def _record_account_selection(event, kind):
    if PROFILE != 'center':
        return
    text = entry.helpers.extract_plain_text(event)
    if kind == 'my_don':
        valid, slot = parse_my_don_text(text)
        cleaned = '我的小咚'
    elif kind == 'tcloud':
        valid, slot = parse_tcloud_text(text)
        cleaned = 'tcloud'
    else:
        slot, cleaned = parse_song_metric_text(text)
        valid = slot is not None
    if not valid or slot is None:
        return
    selector = _account_selector()
    selector.set_slot(event, slot)
    if kind == 'song_metric_query':
        selector.set_cleaned_text(event, cleaned)


async def don_eligible(event: Event):
    return parse_my_don_text(entry.helpers.extract_plain_text(event))[0]

my_don = (on_message(rule=entry.feature_on('taiko') & Rule(don_eligible)) if PROFILE=='center'
          else on_fullmatch('我的小咚',rule=entry.feature_on('taiko')))
my_don._sakura_patterns = (r'^我的小咚$',)


class MetricImageError(Exception):
    """Keep the legacy uncaught list/composition failure boundary."""


def render(private, options, error=None, *, kind="my_don", text=""):
    metric = import_module(f".{PROFILE}.display_support.metric", __package__)
    if private.current_failure:
        if private.current_failure.missing:
            raise FileNotFoundError('userdata not found')
        raise ValueError(private.current_failure.message)
    if error is not None:
        raise error
    module = import_module(f'.{PROFILE}.display_support.draw_dress', __package__)
    userdata = thaw(private.current)
    if kind in ('my_don', 'tcloud'):
        image = module.render_my_don_image(private.authorized_target.user_id, userdata=userdata, **options)
        if kind == 'my_don':
            return image
    if kind == 'tcloud':
        cloud = import_module(f'.{PROFILE}.display_support.tcloud', __package__)
        return cloud.render_tcloud_image(userdata, my_don_img=image)
    match = re.match(metric.SONG_METRIC_QUERY_PATTERN, text, re.I)
    if not match:
        raise ValueError('invalid metric command')
    if match.group('ng') is not None:
        mode='ng'; value=int(match.group('ng')); label=f'{value}不可'
    elif match.group('ok') is not None:
        mode='ok'; value=int(match.group('ok')); label=f'{value}可'
    elif match.group('single_ok') is not None:
        mode='single_ok'; value=None; label='单可'
    else:
        mode='dondaful'; value=None; label='全良'
    records=userdata.get('songs')
    records=[row for row in records if isinstance(row,dict)] if isinstance(records,list) else []
    matched=metric._collect_song_metric_matches(records,mode,value,metric._parse_song_metric_order(match.group('order')))
    image = module.render_my_don_image(private.authorized_target.user_id, userdata=userdata, **options)
    try:
        listing=metric._render_song_metric_list_image(label,matched[:metric.SONG_METRIC_MAX_SHOW],len(matched))
        return metric._compose_song_metric_result_image(image,listing)
    except Exception as error:
        raise MetricImageError() from error


async def handle(matcher,event,kind="my_don"):
    if kind=="tcloud" and external_bot(event):return
    _record_account_selection(event, kind)
    actor=entry.helpers._normalize_identity_key(entry.helpers.get_identity_key(event=event))
    principal,_=entry.helpers._resolve_requested_identity_key(event)
    provider=entry.create_provider()
    try:
        private=provider.prepare_display(actor,principal)
    except entry.TinfoDenied as error:
        message=entry.helpers._taiko_bind_usage_message(event) if error.status==404 else '查不到呢，可能不给看哦~'
        if kind=='tcloud':await matcher.finish(message,reply_message=True)
        else:await entry.helpers._finish_text_reply(matcher,event,message)
        return
    except Exception as error:
        accepted=(entry.MergedBindError,entry.TinfoUnavailable) if PROFILE=='center' else (entry.UserdataProviderError,entry.TinfoUnavailable)
        if not isinstance(error,accepted):raise
        try:
            provider.verify_initial()
            message=('查询失败了，请稍后再试~' if kind=='song_metric_query' else '生成失败了，请稍后再试~') if PROFILE=='client' and isinstance(error,entry.UserdataProviderError) else str(error)
            await entry.helpers._finish_text_reply(entry.AuthorizedDelivery(matcher,provider,None),event,message)
        except (entry.TinfoDenied,entry.TinfoUnavailable):
            await entry.helpers._finish_text_reply(matcher,event,'查不到呢，可能不给看哦~')
        return
    try:
        provider.verify(private)
        delivery=entry.AuthorizedDelivery(matcher,provider,private)
        if PROFILE=='client':
            from taiko_bot.public_data import ensure_asset_resource_available
            from taiko_bot.settings import get_settings
            ok,message=ensure_asset_resource_available(('core-assets','dress-assets','nameplate-assets'),get_settings())
            if not ok:
                await entry.helpers._finish_text_reply(delivery,event,message)
                return
        try:
            image=render(private,dict(getattr(provider,'display_options',{})),getattr(provider,'display_error',None),kind=kind,text=entry.helpers.extract_plain_text(event))
        except MetricImageError as error:
            raise error.__cause__
        except FileNotFoundError:
            await entry.helpers._finish_text_reply(delivery,event,'请更新数据后使用~' if kind=='my_don' else '您还未上传数据哦~请先发送“taikoupdate”进行上传')
            return
        except Exception as error:
            message=('没有可用于生成词云的游玩数据~' if kind=='tcloud' and isinstance(error,ValueError) else '查询失败了，请稍后再试~' if kind=='song_metric_query' else '生成失败了，请稍后再试~')
            await entry.helpers._finish_text_reply(delivery,event,message)
            return
        provider.verify(private)
        await entry.helpers._finish_image_reply(delivery,event,image,**(dict(prefer_markdown_image=True,markdown_image_name='tcloud') if kind=='tcloud' else {}))
    except (entry.TinfoDenied,entry.TinfoUnavailable):
        await entry.helpers._finish_text_reply(matcher,event,'授权已失效，请重新查询。' if PROFILE=='client' else '查不到呢，可能不给看哦~')


@my_don.handle()
async def my_don_handle(matcher: Matcher,event: Event):
    await handle(matcher,event)


def external_bot(event):
    if entry.helpers.is_qq_official_event(event):return False
    return any(seg.type=='at' and seg.data.get('qq')=='3889003795' for seg in event.get_message())


async def cloud_eligible(event: Event):
    if external_bot(event):return False
    return parse_tcloud_text(entry.helpers.extract_plain_text(event))[0]


# Parsing constants are public-only and import no player data providers.
song_metric_query=on_regex(METRIC_QUERY_PATTERN,flags=re.I,rule=entry.feature_on('taiko'))
tcloud=on_message(rule=entry.feature_on('taiko') & Rule(cloud_eligible),block=False)
tcloud._sakura_patterns = (re.compile(r'^(?:tcloud|太鼓词云|词云)\s*$', re.I),)


@song_metric_query.handle()
async def song_metric_query_handle(matcher: Matcher,event: Event):
    await handle(matcher,event,'song_metric_query')


@tcloud.handle()
async def tcloud_handle(matcher: Matcher,event: Event):
    await handle(matcher,event,'tcloud')
