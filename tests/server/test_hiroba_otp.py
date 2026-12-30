from types import SimpleNamespace

import pytest

from taiko_bot.runtime.player.center.hiroba import login_test, otp
from taiko_bot.runtime.player.center.hiroba.client import HirobaOtpRequired

URL = ('https://account.bandainamcoid.com/loginOtp.html?client_id=nbgi_taiko'
       '&redirect_uri=https%3A%2F%2Fdonderhiroba.jp%2Flogin_process.php&prompt=login')
CARD = '123456789012'


class Session:
    def __init__(self):
        self.closed = False
        self.calls = []
        self.cookies = []
        self.replies = [{'result': 'OK'}, {'result': 'OK', 'redirect': 'https://donderhiroba.jp/login_process.php'}]

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: self.replies.pop(0))

    def get(self, url, **kwargs):
        return self.request('GET', url, **kwargs)

    def post(self, url, **kwargs):
        return self.request('POST', url, **kwargs)

    def close(self):
        self.closed = True


class Client:
    def __init__(self, **kwargs):
        self.session = Session()
        self.timeout = 20

    def login(self, *args, **kwargs):
        raise HirobaOtpRequired('verification', challenge_url=URL)

    def set_token(self, value):
        self.token = value

    def fetch_mypage(self):
        return '<div id="mydon_area"><div>title</div><div>nickname</div><div class="detail"><p>太鼓番：' + CARD + '</p></div></div>'


@pytest.fixture
def flow(monkeypatch):
    state = {'observation': 'same', 'now': 1000, 'reads': []}
    def authorize(actor):
        state['reads'].append(actor)
        return (state['observation'], CARD, lambda: ('test@example.invalid', 'synthetic'))
    monkeypatch.setattr(otp, '_resolve_oauth_start_url', lambda s, u: u)
    monkeypatch.setattr(otp, '_complete_hiroba_oauth', lambda s, u, **k: 'synthetic-session')
    return login_test.LoginTests(authorize, Client, lambda: state['now']), state


def test_real_challenge_continues_same_session(flow):
    tests, state = flow
    assert '邮箱验证码' in tests.start('onebot_v11:a')
    session = tests.pending['onebot_v11:a'].client.session
    assert '测试成功' in tests.submit('onebot_v11:a', '123456')
    assert [c[0] for c in session.calls] == ['GET', 'POST']
    assert session.calls[1][1].endswith('/v3/login/otp_input')
    assert session.calls[1][2]['data']['otp'] == '123456'
    assert session.calls[1][2]['data']['skip_check'] == '0'
    assert session.calls[1][2]['data']['env_info'] == '{"mobile":false,"platform":"Windows"}'
    assert session.closed and not tests.pending
    assert set(state['reads']) == {'onebot_v11:a'}


def test_actor_and_channel_isolation(flow):
    tests, _ = flow
    tests.start('onebot_v11:a')
    session = tests.pending['onebot_v11:a'].client.session
    for actor in ('qq_official:a', 'onebot_v11:b'):
        assert '没有有效' in tests.submit(actor, '123456')
    assert len(session.calls) == 1
    tests.cancel('onebot_v11:a')
    assert session.closed and not tests.pending


def test_expiry_closes_cookie_session(flow):
    tests, state = flow
    tests.start('a')
    session = tests.pending['a'].client.session
    state['now'] += 600
    assert '没有有效' in tests.submit('a', '123456')
    assert session.closed and len(session.calls) == 1


def test_binding_change_prevents_submission(flow):
    tests, state = flow
    tests.start('a')
    session = tests.pending['a'].client.session
    state['observation'] = 'changed'
    with pytest.raises(ValueError, match='绑定已变化'):
        tests.submit('a', '123456')
    assert session.closed and len(session.calls) == 1


def test_three_wrong_codes_consume_challenge(flow):
    tests, _ = flow
    tests.start('a')
    session = tests.pending['a'].client.session
    session.replies = [{'input_error': {'otp': 'private provider message'}}] * 3
    assert '重试' in tests.submit('a', '123456')
    assert '重试' in tests.submit('a', '123456')
    assert '次数已用完' in tests.submit('a', '123456')
    assert session.closed and not tests.pending


def test_network_failure_closes_session(flow):
    tests, _ = flow
    tests.start('a')
    session = tests.pending['a'].client.session
    session.replies.clear()
    with pytest.raises(IndexError):
        tests.submit('a', '123456')
    assert session.closed and not tests.pending


@pytest.mark.parametrize('url', ['https://evil.invalid/loginOtp.html', URL.replace('nbgi_taiko', 'other'),
                                     URL + '&mode=fa', URL.replace('https:', 'http:')])
def test_untrusted_challenge_never_contacts_provider(url):
    client = Client()
    with pytest.raises(Exception):
        otp.EmailChallenge(client, url, CARD)
    assert not client.session.calls


def test_rate_limit_and_restart(flow):
    tests, state = flow
    tests.start('a')
    assert '频繁' in tests.start('a')
    tests.cancel('a')
    assert '频繁' in tests.start('a')
    state['now'] += 60
    assert '邮箱验证码' in tests.start('a')
    tests.close()


def test_invalid_format_not_sent_to_provider(flow):
    tests, _ = flow
    tests.start('a')
    session = tests.pending['a'].client.session
    assert '未通过' in tests.submit('a', '１２３４５６')
    assert len(session.calls) == 1
    tests.close()
