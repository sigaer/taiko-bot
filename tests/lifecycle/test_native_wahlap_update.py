"""Sender/current command regression and no-IO invalid/update admission cases."""
import ast
import asyncio
import json
import os
from pathlib import Path
import re
import types
import pytest
from taiko_bot.runtime.player.center import native_wahlap_update as native
from taiko_store import PublicationError

SOURCE=Path(__file__).resolve().parents[2]/'taiko_bot/runtime/player/center'

@pytest.mark.parametrize('principal,identity',[(None,'12345'),('12345','12345'),('onebot_v11:1 ','12345'),('qq_official:','12345'),
    ('qq_official:A','../other'),('qq_official:A','981234567890123456'),('qq_official:A',None)])
def test_invalid_sender_or_source_never_connects(principal,identity):
    with pytest.raises(native.NativeWahlapDenied):native.update_native_wahlap(principal,identity,
        connection_factory=lambda:pytest.fail('Invalid update connected'),userdata_root='/var/tmp/unused')

def test_native_admission_refusal_happens_before_sql(monkeypatch):
    monkeypatch.setattr(native,'_admission',types.SimpleNamespace(acquire=lambda **kwargs:False))
    with pytest.raises(native.NativeWahlapUnavailable):native.update_native_wahlap('onebot_v11:12345','111',
        connection_factory=lambda:pytest.fail('Unadmitted update connected'),userdata_root='/var/tmp/unused')

def namespace(names,values,ns=None):
    if ns is None:ns={}
    ns.setdefault('os',os)
    from taiko_bot.runtime.player.lifecycle_authority import delivery_for
    from taiko_bot.dan_grades import with_dan_promotion
    ns['with_dan_promotion']=with_dan_promotion
    ns['delivery_for']=delivery_for
    ns.update({'__package__':'taiko_bot.runtime.player.center',**values})
    nodes=[ast.ImportFrom(module='__future__',names=[ast.alias(name='annotations')],level=0)]
    for node in ast.parse((SOURCE/'lifecycle_host.py').read_text()+'\n'+(SOURCE/'update_cluster.py').read_text()).body:
        if getattr(node,'name','') in names:node.decorator_list=[];nodes.append(node)
    exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),'<actual-native-Wahlap>','exec'),ns);return ns

def values():return {'asyncio':asyncio,'_is_external_bot_mentioned':lambda e:False,'_is_update_command_targeting_other_account':lambda e:False,
    '_parse_update_command':lambda text:{'show_all':text.endswith(' all')},'extract_plain_text':lambda e:getattr(e,'text','更新广场'),
    '_normalize_identity_key':lambda p:p,'get_identity_key':lambda **kw:'qq_official:Sender_',
    '_get_current_bind_entry':lambda p:{'ids':['111'],'sources':{'111':'wahlap'}},'_get_current_bind_taiko_id':lambda entry:'111',
    '_get_selected_bind_slot_number':lambda entry:1,'_infer_bind_source':lambda *a:'wahlap','try_acquire_taiko_update_slot':lambda identity:True,
    '_get_taiko_bind_info':lambda *a:pytest.fail('Updated handler made a separate legacy current query'),'update':object()}

@pytest.mark.parametrize('show_all',[False,True])
def test_actual_handler_forwards_own_sender_and_captured_current_with_image_mode(show_all):
    calls=[];images=[];texts=[]
    def update(identity,**kwargs):calls.append((identity,kwargs));return {'ok':True,'image':b'synthetic-boundary','danPromotion':{'grade':6,'gold':True}}
    async def image(*args,**kwargs):images.append(kwargs)
    async def text(*args,**kwargs):texts.append(args)
    ns=namespace({'update_handle'},{**values(),'_execute_taiko_update':update,'_finish_image_reply':image,'_finish_text_reply':text})
    asyncio.run(ns['update_handle'](types.SimpleNamespace(text='taikoupdate all' if show_all else '更新广场',mention='qq_official:Foreign')))
    assert calls==[('111',{'identity_key':'qq_official:Sender_','show_all_changes':show_all,'include_changes_image':True})]
    assert len(images)==1 and not texts and images[0]['prefer_markdown_image'] is True
    assert '恭喜取得初段金合格！' in images[0]['prefix_text']

def test_unqualified_adapter_never_imports_writer_or_connects():
    ns=namespace({'_execute_taiko_update'},{})
    assert ns['_execute_taiko_update']('111')['ok'] is False

def test_actual_handler_metadata_failure_has_fixed_state_copy():
    replies=[]
    def failed(*args):raise RuntimeError('/private/password')
    async def text(*args,**kwargs):replies.append(args[2])
    ns=namespace({'update_handle'},{**values(),'_get_current_bind_entry':failed,'_finish_text_reply':text})
    asyncio.run(ns['update_handle'](object()))
    assert replies==['绑定服务暂不可用，请稍后重试。']

def test_actual_update_adapter_hides_private_driver_details(monkeypatch):
    def failed(*args,**kwargs):raise RuntimeError('/private/password')
    monkeypatch.setattr(native,'update_native_wahlap',failed)
    ns=namespace({'_execute_taiko_update'},{'Path':Path,'os':__import__('os'),'_get_taiko_db_connection':object()})
    result=ns['_execute_taiko_update']('111',identity_key='onebot_v11:12345')
    assert result['ok'] is False and 'password' not in result['message']

@pytest.mark.parametrize('promotion,tail', [({}, ''), ({'danPromotion': {'grade': 15, 'gold': False}}, '\n恭喜取得十段合格！')])
def test_first_bind_auto_update_carries_owner_and_retains_existing_success_copy(promotion,tail):
    calls=[]
    def update(identity,**kwargs):calls.append((identity,kwargs));return {'ok':True,'image':None,**promotion}
    ns=namespace({'_build_bind_auto_update_result'},{'_execute_taiko_update':update})
    assert ns['_build_bind_auto_update_result']('onebot_v11:12345','111',False) is None
    result=ns['_build_bind_auto_update_result']('onebot_v11:12345','111',True)
    assert result['message']=='首次绑定已自动执行一次 taikoupdate。'+tail
    assert calls==[('111',{'identity_key':'onebot_v11:12345','include_changes_image':True})]

def test_selected_retained_official_and_cooldown_commands(monkeypatch):
    module=types.ModuleType('actual_native_wahlap_commands')
    async def finish(*args,**kwargs):pass
    namespace({'update_handle'},{**values(),'_execute_taiko_update':lambda *a,**kw:None,'_finish_text_reply':finish,
        'resolve_target_identity_key':lambda **kw:'qq_official:Foreign'},module.__dict__)
    class Group:
        def __init__(self,**kwargs):self.text='更新广场'
    class Segment:
        def __init__(self,*args):pass
    tree=ast.parse((Path(__file__).parent/'test_official_update_behavior.py').read_text())
    nodes=[node for node in tree.body if getattr(node,'name','') in {'test_update_handle_ignores_mentioned_user_for_official_group','test_update_handle_reports_cooldown_and_skips_fetch'}]
    ns={'asyncio':asyncio,'_load_taiko_module':lambda:module,'FakeQQGroupEvent':Group,'FakeSegment':Segment}
    exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),'<retained-official-update-tests>','exec'),ns)
    for node in nodes:ns[node.name](monkeypatch)

def test_retained_bind_image_reply_runs_actual_adapter(monkeypatch):
    module=types.ModuleType('actual_bind_success_reply')
    async def finish(*args,**kwargs):pass
    namespace({'_finish_bind_success_reply'},{'_finish_image_reply':finish,'_finish_text_reply':finish,
        '_is_qq_official_event':lambda event:True,'MatcherException':RuntimeError},module.__dict__)
    tree=ast.parse((Path(__file__).parent/'test_bind_auto_update_reply.py').read_text())
    nodes=[node for node in tree.body if getattr(node,'name','') in {'_FakeQQGroupEvent','test_finish_bind_success_reply_prefers_image_when_auto_update_has_result'}]
    ns={'asyncio':asyncio,'_load_taiko_module':lambda:module}
    exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),'<retained-bind-auto-update-image>','exec'),ns)
    ns['test_finish_bind_success_reply_prefers_image_when_auto_update_has_result'](monkeypatch)

def test_actual_owned_upstream_rejects_fuzzy_profile_before_writer(monkeypatch,tmp_path):
    import taiko_bot.runtime.player.center.update_user as update
    config=tmp_path/'synthetic-public-config.json';config.write_text(json.dumps({'cookie':'synthetic-public-cookie'}));monkeypatch.setenv('TAIKO_WAHLAP_CONFIG_PATH',str(config))
    def post(url,**kwargs):
        return types.SimpleNamespace(status_code=200,json=lambda:{'message':'ok','data':{'players':[{'userid':'foreign'}]}} if '/search/player' in url else {'message':'ok','data':{'playedRecords':{'scoreInfo':[]}}})
    monkeypatch.setattr(update.requests,'post',post);monkeypatch.setattr(update.requests,'get',lambda *a,**kw:types.SimpleNamespace(status_code=200,json=lambda:{'data':{}}))
    monkeypatch.setattr(update,'save_userdata',lambda *a,**kw:pytest.fail('Foreign profile reached writer'))
    with pytest.raises(PublicationError):update.getUserData('12345',publication_store=object())
    assert update._select_search_player([{'userid':'foreign'}],'12345')=={'userid':'foreign'}


@pytest.mark.parametrize("platform", ["qq", "onebot"])
@pytest.mark.parametrize("first_bind", [False, True])
def test_celebration_precedes_original_reply(monkeypatch, platform, first_bind):
    from unittest.mock import AsyncMock
    from taiko_bot.runtime.player.center import messages

    calls = []

    async def send(msg, **kwargs):
        calls.append(("send", msg, kwargs))

    async def finish(*args, **kwargs):
        calls.append(("finish", args, kwargs))

    matcher = types.SimpleNamespace(send=send, finish=finish)
    event = types.SimpleNamespace(text="更新广场")
    if platform == "qq":
        event.group_openid = "synthetic-group"
    published = []
    def cache(image, prefix):
        published.append((prefix, image))
        return "https://fixture.invalid/" + prefix + ".png"
    monkeypatch.setattr(messages, "cache_markdown_image_url", cache)
    result = dict(ok=True, message="更新成功！", image=b"changes", celebration=b"party",
                  danPromotion={"grade":15,"gold":True})
    fallback = AsyncMock()
    env = {**values(), "host":messages, "send_image_reply":messages.send_image_reply,
           "update":matcher, "_execute_taiko_update":lambda *a,**k:result,
           "_finish_text_reply":fallback, "_is_qq_official_event":messages.is_qq_official_event}
    ns = namespace({"update_handle","_finish_image_reply","_build_bind_auto_update_result",
                    "_finish_bind_success_reply"}, env)
    if first_bind:
        auto = ns["_build_bind_auto_update_result"]("qq_official:Sender_", "111", True)
        asyncio.run(ns["_finish_bind_success_reply"](matcher,event,"绑定成功！",auto))
    else:
        asyncio.run(ns["update_handle"](event))
    fallback.assert_not_awaited()
    if platform == "qq":
        assert published == [("dan-promotion",b"party"),("taikoupdate",b"changes")]
        assert [row[0] for row in calls] == ["send","send","finish"]
        assert [s.type for s in calls[0][1]] == ["markdown"]
        assert [s.type for s in calls[1][1]] == ["markdown","keyboard"]
        assert "十段金合格" in calls[1][1][0].data["markdown"].content
    else:
        assert not published and [row[0] for row in calls]==["send","finish"]
        assert calls[0][1].type=="image" and calls[0][2]["reply_message"]
        assert "十段金合格" in str(calls[1][1][0])
        assert calls[1][1][0][-1].type=="image"


def test_failed_celebration_does_not_repeat_update_or_drop_reply():
    from unittest.mock import AsyncMock, Mock
    from taiko_bot.runtime.player.authority import TinfoDenied
    result = dict(ok=True, image=b"changes", celebration=b"party")
    update = Mock(return_value=result)
    send = AsyncMock(side_effect=TimeoutError())
    finish = AsyncMock()
    ns = namespace({"update_handle"},{**values(), "host":types.SimpleNamespace(send_image_reply=send),
        "_execute_taiko_update":update, "_finish_image_reply":finish})
    asyncio.run(ns["update_handle"](object()))
    update.assert_called_once()
    send.assert_awaited_once()
    finish.assert_awaited_once()
    send.side_effect = TinfoDenied()
    with pytest.raises(TinfoDenied):
        asyncio.run(ns["update_handle"](object()))
    finish.assert_awaited_once()
