"""Private, bounded login rehearsal. No credentials, scores or bindings are written."""
from dataclasses import dataclass
from threading import RLock
from time import monotonic

from .client import HirobaClient, HirobaOtpRequired
from .otp import EmailChallenge, InvalidOtp
from .parser import parse_profile


@dataclass
class Pending:
    client: object
    observation: object
    identity: str
    expires: float
    challenge: object = None
    attempts: int = 0
    busy: bool = True


def authorization(actor):
    from da2.hiroba import _authorization
    from ..bot_binding_mutation import _read
    from da2 import runtime
    from da2.hiroba import _decode
    with runtime.session('principal', readonly=True) as cur:
        rows, virtual = _read(cur, actor, locked=False)
    card = next((r for r in rows if r.current and r.source == 'hiroba'), None)
    if not card or virtual:
        raise ValueError('请先切换到自己的 Hiroba 绑定账号。')
    observation, envelope = _authorization(actor, card.identity, True)
    return observation, card.identity, lambda: _decode(card.identity, envelope)


class LoginTests:
    def __init__(self, authorize=authorization, factory=HirobaClient, clock=monotonic):
        self.authorize, self.factory, self.clock = authorize, factory, clock
        self.pending, self.last = {}, {}
        self.lock = RLock()

    def cleanup(self):
        with self.lock:
            for actor, pending in list(self.pending.items()):
                if pending.expires <= self.clock() and not pending.busy:
                    self._close(actor)
            self.last = {a: t for a, t in self.last.items() if t + 600 > self.clock()}

    def _close(self, actor):
        pending = self.pending.pop(actor, None)
        if pending:
            pending.client.session.close()

    def close(self):
        with self.lock:
            for actor in list(self.pending):
                self._close(actor)

    def _verify(self, actor, pending):
        if self.clock() >= pending.expires:
            raise ValueError('登录测试已过期，请重新开始。')
        observation, identity, _ = self.authorize(actor)
        if observation != pending.observation or identity != pending.identity:
            raise ValueError('绑定已变化，请重新开始测试。')

    def start(self, actor):
        self.cleanup()
        with self.lock:
            if actor in self.pending or self.last.get(actor, -600) + 60 > self.clock():
                return '已有测试正在进行或请求过于频繁，请稍后再试。'
            if len(self.pending) >= 32 or len(self.last) >= 1024:
                return '登录测试繁忙，请稍后重试。'
            observation, identity, read = self.authorize(actor)
            pending = Pending(self.factory(timeout=20), observation, identity, self.clock() + 600)
            self.pending[actor] = pending
            self.last[actor] = self.clock()
        keep = False
        try:
            credentials = read()
            if not credentials:
                return '该账号没有个人登录凭据，请先绑定 Hiroba 账号。'
            try:
                pending.client.login(*credentials, taiko_no=identity)
            except HirobaOtpRequired as error:
                pending.challenge = EmailChallenge(pending.client, error.challenge_url, identity)
                pending.challenge.prepare()
                self._verify(actor, pending)
                keep = True
                return ('万代要求邮箱验证码，请查看该账号邮箱。\n'
                        '请在 10 分钟内私聊发送“hiroba验证码 6位数字”。\n'
                        '可发送“取消hiroba登录”结束测试。')
            profile = parse_profile(pending.client.fetch_mypage())
            self._verify(actor, pending)
            if profile.taiko_no != identity:
                raise ValueError('登录后的卡号不匹配。')
            return f'Hiroba 登录测试成功，太鼓番 {identity}，本次无需验证码。'
        finally:
            with self.lock:
                pending.busy = False
                if not keep:
                    self._close(actor)

    def submit(self, actor, code):
        self.cleanup()
        with self.lock:
            pending = self.pending.get(actor)
            if not pending:
                return '没有有效的验证码会话，请先发送“测试hiroba登录”。'
            if pending.busy:
                return '上一次请求仍在处理中，请稍后重试。'
            pending.busy = True
            pending.attempts += 1
        keep = False
        try:
            self._verify(actor, pending)
            try:
                pending.challenge.submit(code)
            except InvalidOtp:
                keep = pending.attempts < 3 and pending.expires > self.clock()
                return ('验证码未通过，请核对后重试。' if keep else
                        '验证码尝试次数已用完或会话过期，请重新开始测试。')
            self._verify(actor, pending)
            return f'Hiroba 验证码登录测试成功，太鼓番 {pending.identity}。'
        finally:
            with self.lock:
                pending.busy = False
                if not keep:
                    self._close(actor)

    def cancel(self, actor):
        with self.lock:
            if actor in self.pending and self.pending[actor].busy:
                return '请求仍在处理中，请稍后再取消。'
            self._close(actor)
        return 'Hiroba 登录测试已结束。'
