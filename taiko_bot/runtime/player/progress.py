"""Progress entry for the existing player plugin, using captured private inputs."""
import re
from functools import partial
from importlib import import_module
from nonebot import get_driver, on_message, on_regex
from nonebot.adapters import Event
from nonebot.matcher import Matcher
from nonebot.rule import Rule
from taiko_application.commands import CommandContext, CommandResult
from taiko_application.commands.progress import ProgressPorts, prepare_progress, execute_progress
from taiko_application.private_input import thaw
from . import entry
from .render_executor import RenderExecutor, executor, RenderBusy
from .render_resources import request_resources
from taiko_bot.regional_progress import progress_scope, ProgressCatalogUnavailable

# Private inputs are request-owned; no connection or lease escapes prepare().
# Keep blocking input acquisition separate from the shared two-worker renderer.
input_executor = RenderExecutor(workers=2)
get_driver().on_shutdown(input_executor.shutdown)

PROFILE = entry.profile()
PROGRESS_WITH_PAGE_REGEX = re.compile(r'^(?P<body>.+进度)(?:\s+(?P<page>\d+))?$')
PROGRESS_COMMAND_REGEX = re.compile(r'^(?P<body>.+进度)(?:\s+(?P<rest>.*))?$')
STAR_PROGRESS_REGEX = re.compile(r'^(?P<star>10|[1-9]|一|二|两|三|四|五|六|七|八|九|十)(?:星|★|☆)进度$')
STAR_PROGRESS_VALUE_MAP = dict(zip('一二两三四五六七八九十', (1,2,2,3,4,5,6,7,8,9,10)))
FOREIGN_PROGRESS_COMMANDS = frozenset(('任务进度','账单进度','pjsk进度','twpjsk进度','cnpjsk进度','活动进度'))


def parse_progress_text(text):
    text = (text or '').strip()
    base = PROGRESS_COMMAND_REGEX.fullmatch(text)
    if base is None:
        return None
    body = base.group('body').strip()
    rest = (base.group('rest') or '').strip()
    slot = None
    if PROFILE == 'center':
        from .center import account_selector
        slot, rest = account_selector.take_account_argument(rest)
        rest = rest.strip()
    if rest and not rest.isdigit():
        return None
    return body, (rest or None), slot


def _cleaned_progress_text(body, page):
    return body + (f' {page}' if page else '')


def extract_match(event):
    parsed = parse_progress_text(entry.helpers.extract_plain_text(event))
    if parsed is None:
        return None
    body, page, slot = parsed
    cleaned = _cleaned_progress_text(body, page)
    if (PROFILE == 'center' and slot is not None
            and body.strip().casefold() not in FOREIGN_PROGRESS_COMMANDS):
        from .center import account_selector
        account_selector.set_slot(event, slot)
    return PROGRESS_WITH_PAGE_REGEX.fullmatch(cleaned)


async def eligible(event: Event):
    parsed = parse_progress_text(entry.helpers.extract_plain_text(event))
    return bool(parsed and parsed[0].strip().casefold() not in FOREIGN_PROGRESS_COMMANDS)


matcher = (on_message(rule=entry.feature_on('taiko') & Rule(eligible)) if PROFILE == 'center'
           else on_regex(r'^.+进度(?:\s+\d+)?$', rule=entry.feature_on('taiko') & Rule(eligible)))
matcher._sakura_patterns = (re.compile(r'^(?!(?:' + '|'.join(sorted(FOREIGN_PROGRESS_COMMANDS)) + r')$).+进度(?:\s+\d+)?$'),)


def modules():
    base = f'.{PROFILE}.progress_support'
    return tuple(import_module(base + '.' + name, __package__) for name in ('render','dani_progress','progress_catalog'))


def build_ports(current, history, render, dani, catalog, failure=None):
    # Public catalogs and request parsing belong to Host preparation. Renderers
    # receive only captured current/history, including the captured dress profile.
    def names():
        from taiko_bot.progress_data import load
        value = load(render.BASE / 'songs/music_donda_list.json')
        if not isinstance(value, dict) or not value:
            raise ProgressCatalogUnavailable("进度曲目列表暂不可用。")
        return set(value)
    def captured_render(function, **kwargs):
        if failure is not None and not failure.missing:
            raise ValueError(failure.message)
        return function(userdata=current, **kwargs)
    return ProgressPorts(STAR_PROGRESS_REGEX=STAR_PROGRESS_REGEX,
        _load_decimal_progress_set=catalog.available_const_progress_keys,
        _load_pass_progress_set=catalog.available_pass_progress_keys,
        _load_progress_name_set=names,
        _load_star_progress_set=catalog.available_star_progress_values,
        _parse_star_progress_value=lambda raw: int(raw) if raw.isdigit() else STAR_PROGRESS_VALUE_MAP.get(raw),
        parse_dani_progress_request=dani.parse_dani_progress_request,
        render_dani_progress_image_bytes=partial(captured_render,dani.render_dani_progress_image_bytes,history_snapshots=history),
        **{name: partial(captured_render,getattr(render,name)) for name in (
            'render_pass_progress_image_bytes','render_progress_image_bytes',
            'render_progress_image_bytes_by_list','render_star_progress_image_bytes')})


@matcher.handle()
async def progress_handle(matcher: Matcher, event: Event):
    prepared_command = prepare_progress(CommandContext(match=extract_match(event)), None)
    if isinstance(prepared_command, CommandResult):
        await entry.deliver(matcher,event,prepared_command)
        return
    if prepared_command is None:
        return
    render, dani, catalog = modules()
    request = dani.parse_dani_progress_request(prepared_command[0])
    history_version = dani.DOJO_DATA_VERSION if PROFILE == 'center' else dani.CURRENT_DANI_VERSION
    include_history = bool(request and (request['version'] in dani.DOJO_VERSIONS if PROFILE == 'center' else request['version'] == history_version))
    history_options = {'include_history': include_history}
    if PROFILE == 'center':
        history_options['history_dan_version'] = request['version'] if request else history_version
        history_options['history_dan_id'] = dani.get_dan_id_by_grade_name(request['grade']) if include_history else None
    actor = entry.helpers._normalize_identity_key(entry.helpers.get_identity_key(event=event))
    principal, _ = entry.helpers._resolve_requested_identity_key(event)
    provider = entry.create_provider()
    try:
        private = await input_executor.run(
            lambda: provider.prepare(actor, principal, **history_options),
            timeout=120 if PROFILE == 'center' else 180,
            inherit_context=PROFILE == 'center')
    except (RenderBusy, TimeoutError):
        await entry.helpers._finish_text_reply(matcher,event,'查询请求较多或已超时，请稍后再试。')
        return
    except entry.TinfoDenied as error:
        if error.status == 404:
            await entry.helpers._finish_text_reply(matcher,event,entry.helpers._taiko_bind_usage_message(event))
        await entry.helpers._finish_text_reply(matcher,event,'查不到呢，可能不给看哦~')
    except Exception as error:
        accepted = (entry.MergedBindError,entry.TinfoUnavailable) if PROFILE == 'center' else (entry.UserdataProviderError,entry.TinfoUnavailable)
        if not isinstance(error,accepted):
            raise
        try:
            provider.verify_initial()
            await entry.helpers._finish_text_reply(entry.AuthorizedDelivery(matcher,provider,None),event,str(error))
        except (entry.TinfoDenied,entry.TinfoUnavailable):
            await entry.helpers._finish_text_reply(matcher,event,'查不到呢，可能不给看哦~')
    try:
        provider.verify(private)
        delivery = entry.AuthorizedDelivery(matcher,provider,private)
        if PROFILE == 'client':
            from taiko_bot.public_data import ensure_asset_resource_available
            from taiko_bot.settings import get_settings
            ok,message = ensure_asset_resource_available(('core-assets',),get_settings())
            if not ok:
                await entry.helpers._finish_text_reply(delivery,event,message)
        @request_resources
        def calculate():
            current,history = thaw(private.current),thaw(private.history) or ()
            def execute():
                ports = build_ports(current,history,render,dani,catalog,private.current_failure)
                return execute_progress(CommandContext(user_id=private.authorized_target.user_id,
                    assets_base=str(render.BASE/'assets'),profile=PROFILE),ports,prepared_command)
            # Historical dojo courses are fixed by the requested version;
            # today's regional song roster applies to song-progress views.
            if request:
                return execute()
            try:
                with progress_scope(catalog.SONG_DATA_PATH, provider.progress_source) as scope:
                    result = execute()
                    if result is not None and result.kind == 'image':
                        from dataclasses import replace
                        hint = f"曲目范围：{scope.label}"
                        if scope.region == 'overseas':
                            hint += "（按海外曲库证据；具体地区限制以机台为准）"
                        result = replace(result, prefix_text='\n'.join(filter(None, (result.prefix_text, hint))))
                    return result
            except ProgressCatalogUnavailable as error:
                return CommandResult('text', str(error))
        try:
            result = await executor.run(calculate)
        except (RenderBusy, TimeoutError):
            await entry.helpers._finish_text_reply(delivery,event,'绘图请求较多或已超时，请稍后再试。')
            return
        provider.verify(private)
        if result is not None:
            await entry.deliver(delivery,event,result)
    except (entry.TinfoDenied,entry.TinfoUnavailable):
        await entry.helpers._finish_text_reply(matcher,event,'授权已失效，请重新查询。' if PROFILE == 'client' else '查不到呢，可能不给看哦~')
