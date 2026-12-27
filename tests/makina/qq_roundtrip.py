"""Exercise QQ's dispatch, message API, HTTP and result model with only an in-memory driver."""
import json
import re
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

from nonebot.adapters.qq import Bot
from nonebot.adapters.qq.models.payload import Dispatch
from nonebot.drivers import HTTPClientMixin, Response
from nonebot.exception import FinishedException
from yarl import URL

from taiko_bot.runtime.qq_adapter import Adapter
from taiko_bot.runtime.player import makina
from taiko_bot.runtime.player.center import helpers
from taiko_bot.runtime.qq_reference import inbound
from taiko_bot.makina.request_identity import conversation_key, platform_key
from taiko_bot.makina.card_choices import requires_reply


INTERNAL = re.compile(
    r'编号|~[a-z0-9]+|#[a-f0-9]{12}|[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]|'
    r'(?:练习册|信册|回忆册|清单|衣橱)第\d+(?:页|版)|第\d+(?:次分享|笔兑换)|'
    r'加入清单 (?:目标|自主|回忆) \d+|(?:配色 [0-9][0-9][0-9])|(?:回忆卡|商品|收藏回忆|移出清单|清单上移|装备|兑换|试穿|试戴|'
    r'成就详情|回忆详情|取消收藏|分享 回忆|分享 回信|收藏目标|makina 回信|makina 月报) #?\d+(?![\d,]| 星砂)|'
    r'(?:ref_msg_idx|ref_idx|REFIDX_)')


def assert_public(text):
    assert not INTERNAL.search(text), INTERNAL.search(text)[0]


class Press(str):
    def __new__(cls, text, reference):
        instance = super().__new__(cls, text)
        instance.reference = reference
        return instance


def event(kind, text, key=None, actor='bound', room='room', *, ext=None, quoted=None):
    ref = getattr(text, 'reference', None)
    data = dict(content=str(text), id=uuid4().hex if key is None else key, timestamp='2027-01-11T08:00:00+08:00')
    if kind == 'c2c':
        name = 'C2C_MESSAGE_CREATE'
        data['author'] = dict(id=actor, user_openid=actor)
    else:
        name = 'GROUP_AT_MESSAGE_CREATE' if kind == 'group' else 'GROUP_MESSAGE_CREATE'
        data.update(group_id='local', group_openid=room,
                    author=dict(id=actor, member_openid=actor, member_role='member', bot=False))
    if ref is not None or ext is not None:
        data.update(message_type=103, message_scene=dict(source='default',
                    ext=ext if ext is not None else ['msg_idx=new==', 'ref_msg_idx=' + ref]),
                    msg_elements=[dict(message_type=1, msg_idx=ref)] if quoted is None else quoted)
    result = Adapter.payload_to_event(Dispatch(type=name, data=data))
    assert helpers.extract_plain_text(result) == str(text)
    return result


def args(message, bot='2'):
    text = helpers.extract_plain_text(message)
    actor = helpers.get_identity_key(event=message)
    return dict(qq_buttons=True, bot_id=bot, conversation=conversation_key(message, actor),
                reference=inbound(message), request_key=platform_key(message, actor, text))


class WireBot(Bot):
    def __init__(self, index=None, reject=False):
        adapter = object.__new__(Adapter)
        adapter.driver = Mock(spec=HTTPClientMixin)
        adapter.driver.request = self.http
        adapter.get_api_base = lambda: URL('https://example.invalid/')
        super().__init__(adapter, '2', SimpleNamespace(id='2'))
        self.fixed = index
        self.index = 'REFIDX_' + uuid4().hex + '==' if index is None else index
        self.posts, self.keys, self.reject = [], [], reject
        self.sent, self.uploads = [], []

    async def get_authorization_header(self):
        return {}

    async def http(self, request):
        assert request.method == 'POST' and request.url.host == 'example.invalid'
        body = json.loads(json.dumps(request.json))
        if self.reject and body.get('msg_id'):
            return Response(400, content=b'{"code":40034128,"message":"passive"}', request=request)
        if self.posts and self.fixed is None:
            self.index = 'REFIDX_' + uuid4().hex + '=='
        self.posts.append((request.url.path, body))
        self.keys = []
        keyboard = body.get('keyboard', {}).get('content', {}).get('rows', [])
        assert_public(body.get('markdown', {}).get('content', ''))
        assert len(keyboard) <= 5
        for row in keyboard:
            assert 1 <= len(row['buttons']) <= 2
            for button in row['buttons']:
                action, render = button['action'], button['render_data']
                label, text = render['label'], action['data']
                assert render['visited_label'] == label
                assert_public('\n'.join([label, text, action.get('unsupport_tips', '')]))
                assert action['enter'] is True and action['type'] == 2 and action['permission']['type'] == 2
                assert action['reply'] is requires_reply(text)
                press = Press(text, self.index) if action['reply'] else text
                self.keys.append((label, press))
        channel = 'group' if '/groups/' in request.url.path else 'c2c'
        from nonebot.adapters.qq.models.common import MessageKeyboard, MessageMarkdown
        packet = dict(body, media=body.get('media'), actions=self.keys,
                      keyboard=MessageKeyboard.model_validate(body['keyboard']) if 'keyboard' in body else None,
                      markdown=MessageMarkdown.model_validate(body['markdown']) if 'markdown' in body else None)
        self.sent.append((channel, request.url.path.split('/')[-2], packet))
        response = dict(id='unrelated-outbound-id')
        if self.index:
            response.update(ext_info=dict(ref_idx=self.index))
        return Response(200, content=json.dumps(response).encode(), request=request)

    async def deliver(self, message, reply, verify, *, image=False):
        async def send(data):
            return await self.send(message, data)

        async def finish():
            raise FinishedException

        return await makina.send_verified(helpers, SimpleNamespace(send=send, finish=finish, bot=self),
            message, reply.text, verify, image=image, controls=reply.controls, reply=reply)
