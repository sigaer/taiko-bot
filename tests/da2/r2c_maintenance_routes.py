"""Real adapter envelopes for the isolated rollback and post-rollback stages."""
import asyncio
from functools import partial
import os
from types import SimpleNamespace
from unittest.mock import patch


def check(world, text, notice, *, restored):
    from nonebot.adapters.onebot.v11 import GroupMessageEvent, MessageSegment
    from nonebot.adapters.qq import Bot as QQBot
    from nonebot.adapters.qq.event import C2CMessageCreateEvent, GroupAtMessageCreateEvent
    from nonebot.adapters.qq.models.qq import GroupMentionEveryone, GroupMentionUser
    from test_qq_route import InProcessBot, Message, Rule, helpers
    from taiko_bot.makina import request_identity, service
    from taiko_bot.runtime.player import makina as adapter

    class Official(QQBot):
        def __init__(self):
            super().__init__(SimpleNamespace(get_name=lambda: 'QQ'), '2', None)
            self.sent = []

        async def post_c2c_messages(self, openid, **data):
            self.sent.append(('c2c', openid, data))

        async def post_group_messages(self, group_openid, **data):
            self.sent.append(('group', group_openid, data))

        async def call_api(self, *args, **kwargs):
            raise AssertionError('unexpected network endpoint')

    def c2c(key, user='actual'):
        return C2CMessageCreateEvent(id=key, content=text, timestamp=stamp,
                                     author=dict(id=user, user_openid='actual'))

    def group(key, targets=(), room='room'):
        return GroupAtMessageCreateEvent(id=key, content=text, timestamp=stamp,
                                         group_id='local', group_openid=room, mentions=list(targets),
                                         author=dict(id='actual', member_openid='actual',
                                                     bot=False, member_role='member'))

    def one(key, target='1', *, sender=100000, transport=1):
        message = Message(text + ' ')
        message.append(MessageSegment.at(target))
        return GroupMessageEvent(time=world.now, self_id=transport, post_type='message', user_id=100000,
                                 message_type='group', sub_type='normal', message=message, message_id=key,
                                 raw_message=str(message), font=0, sender=dict(user_id=sender), group_id=777)

    qq, ob = Official(), InProcessBot()
    stamp = '2027-01-11T08:00:00+08:00'
    everyone = GroupMentionEveryone(scope='all', is_you=True, username='全体成员')
    other = GroupMentionUser(scope='single', bot=False, id='third', is_you=False,
                             member_openid='third', username='第三人')
    host = SimpleNamespace(helpers=helpers, create_provider=lambda: world.fx.provider, feature_on=lambda _: Rule())
    matcher = adapter.install(host)
    environment = dict(TAIKO_CENTER_ROOT=str(world.fx.root), TAIKO_USERDATA_DIR=str(world.fx.userdata),
                       TAIKO_R21_STATE=str(world.fx.batches), TAIKO_MAKINA_STATE=str(world.path.parent))

    async def dispatch(bot, event):
        state = {}
        assert await matcher.rule(bot, event, state)
        await matcher().run(bot, event, state)
        actor = helpers._normalize_identity_key(helpers.get_identity_key(event=event))
        key = request_identity.platform_key(event, actor, helpers.extract_plain_text(event))
        if key:
            with world.engine.ledger.snapshot() as tx:
                assert request_identity.refused(tx, key)

    async def run():
        for event in (c2c('bad', 'different'), c2c('bad', 'different'), c2c('bad'), c2c(''),
                      group('all', [everyone]), group('all'), group('other', [other]),
                      group('no-address', room='')):
            await dispatch(qq, event)
        for event in (one(801, '24680'), one(801), one(802, 'all'), one(803, ''),
                      one(804, sender=222222), one(805, '2', transport=2)):
            await dispatch(ob, event)
        assert not qq.sent and not ob.sent
        for _ in range(2):
            await dispatch(qq, c2c('private'))
            await dispatch(qq, group('public'))
            await dispatch(ob, one(800))
        if restored:
            assert not qq.sent and not ob.sent
            return
        assert [(kind, target, data['msg_id'], data['content']) for kind, target, data in qq.sent] == [
            ('c2c', 'actual', 'private', notice), ('group', 'room', 'public', notice)]
        assert ob.sent == [notice]

    try:
        with patch.dict(os.environ, environment), patch.object(
                adapter, 'handle_text', partial(service.handle_text, clock=lambda: world.now)):
            asyncio.run(run())
    finally:
        matcher.destroy()
    print('Maintenance audience: 20 deliveries, notices', len(ob.sent) + len(qq.sent), 'restored', restored, flush=True)
