from types import SimpleNamespace

import pytest
import requests

from taiko_bot.runtime.player.center.hiroba import bandai
from taiko_bot.runtime.player.center.hiroba.client import HirobaError
from taiko_bot.runtime.player.center.hiroba.login_test import BandaiLoginTests

EMAIL = 'qa@example.invalid'
PASSWORD = 'MiXeD_SYNTHETIC_123!'
URL = 'https://account.bandainamcoid.com/loginOtp.html?client_id=idportal&redirect_uri=https%3A%2F%2Fwww.bandainamcoid.com%2Fportal%2FaccountPortal'
PORTAL = 'https://www.bandainamcoid.com/portal/accountPortal'
SIGNED_IN = ('<div class="headerPortal-userNickname"><span id="index-nickname-d">BNID_SYNTHETIC</span></div>'
             '<div class="headerPortal-logoutSetting"><form action="/v2/oauth2/logout"></form></div>')


class Session:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []
        self.cookies = requests.cookies.RequestsCookieJar()
        self.closed = False

    def request(self, method, url, **kwargs):
        assert 'donderhiroba' not in url and 'nbgi_taiko' not in str(kwargs)
        assert not url.endswith('/user/index'), 'Sensitive profile forces reauthentication after a successful login'
        self.calls.append((method, url, kwargs))
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        status = value.pop('_status', 200)
        headers = value.pop('_headers', {})
        text = value.pop('_text', '')
        return SimpleNamespace(status_code=status, headers=headers, text=text,
            raise_for_status=lambda: None, json=lambda: value)

    def get(self, url, **kwargs):
        return self.request('GET', url, **kwargs)

    def post(self, url, **kwargs):
        return self.request('POST', url, **kwargs)

    def close(self):
        self.closed = True


def init():
    return {'result': 'OK', 'data': {'redirect_uri': bandai.PORTAL_OAUTH_URL}}


def identity():
    return {'_text': SIGNED_IN}


def setup_flow(responses):
    session = Session(responses)
    client = bandai.BandaiClient(timeout=1)
    client.session.close()
    client.session = session
    now = [1000]
    flow = BandaiLoginTests(factory=lambda **kwargs: client, clock=lambda: now[0])
    # Any accidental Hiroba binding lookup in this portal flow is a failure.
    flow.authorize = lambda *_: pytest.fail('Portal login must not read bindings')
    return flow, client, session, now


def test_password_only_login_verifies_account_without_game_data():
    flow, client, session, _ = setup_flow([init(), {'result':'OK','redirect':PORTAL}, {}, identity()])
    result = flow.start('qq_official:a', EMAIL, PASSWORD)
    assert '成功' in result and '无需邮箱验证码' in result
    form = next(k['data'] for method, url, k in session.calls if url.endswith('/login/idpw'))
    assert form['client_id'] == 'idportal' and form['password'] == PASSWORD
    assert form['retention'] == '0'
    headers = next(k['headers'] for method, url, k in session.calls if url.endswith('/login/idpw'))
    assert headers['Origin'] == 'https://account.bandainamcoid.com'
    assert headers['Referer'] == client.LOGIN_REFERER
    assert session.closed and not flow.pending


def test_otp_continues_original_portal_session_and_closes():
    flow, client, session, _ = setup_flow([init(), {'result':'OK','redirect':URL},
        {'result':'OK'}, {'result':'OK','redirect':PORTAL}, {}, identity()])
    assert '万代验证码' in flow.start('qq_official:a', EMAIL, PASSWORD)
    assert flow.pending['qq_official:a'].client is client
    assert PASSWORD not in repr(flow.pending['qq_official:a'])
    assert '没有有效' in flow.submit('onebot_v11:a', '123456')
    assert len(session.calls) == 3
    assert '验证码登录测试成功' in flow.submit('qq_official:a', '123456')
    assert session.closed and not flow.pending


def test_guest_portal_is_not_reported_as_success():
    flow, client, session, _ = setup_flow([init(), {'result':'OK','redirect':PORTAL}, {}, {'_text':'<html>Sign In</html>'}])
    with pytest.raises(HirobaError, match='not authenticated'):
        flow.start('a', EMAIL, PASSWORD)
    assert session.closed and not flow.pending


@pytest.mark.parametrize('response', [
    {'_status':302, '_headers':{'Location':'https://account.bandainamcoid.com/reauth.html'}},
    {'_text':SIGNED_IN.replace('BNID_SYNTHETIC','')},
    {'_text':SIGNED_IN.replace('/v2/oauth2/logout','/not-logout')},
    {'_text':'<span id="index-nickname-d">BNID_SYNTHETIC</span>'}])
def test_unauthenticated_profile_is_not_success(response):
    flow, _, session, _ = setup_flow([init(), {'result':'OK','redirect':PORTAL}, {}, response])
    with pytest.raises(HirobaError):
        flow.start('a', EMAIL, PASSWORD)
    assert session.closed and not flow.pending


@pytest.mark.parametrize('redirect', ['https://evil.invalid/', 'http://www.bandainamcoid.com/',
    'https://donderhiroba.jp/login_process.php', 'https://user:pass@www.bandainamcoid.com/',
    'https://account.bandainamcoid.com:8443/loginOtp.html'])
def test_external_or_game_redirect_is_never_followed(redirect):
    flow, _, session, _ = setup_flow([init(), {'result':'OK','redirect':redirect}])
    with pytest.raises(HirobaError):
        flow.start('a', EMAIL, PASSWORD)
    assert len(session.calls) == 2 and session.closed


def test_http_redirect_chain_is_checked_at_each_hop():
    flow, _, session, _ = setup_flow([init(), {'result':'OK','redirect':PORTAL},
        {'_status':302, '_headers':{'Location':'https://evil.invalid/'}}])
    with pytest.raises(HirobaError):
        flow.start('a', EMAIL, PASSWORD)
    assert len(session.calls) == 3 and session.closed


def test_otp_failure_limit_expiry_and_cancel():
    flow, _, session, now = setup_flow([init(), {'result':'OK','redirect':URL},
        {'result':'OK'}, *[{'result':'NG','input_error':{'otp':'invalid'}} for _ in range(3)]])
    flow.start('a', EMAIL, PASSWORD)
    for _ in range(2):
        assert '重试' in flow.submit('a','123456')
    assert '次数已用完' in flow.submit('a','123456')
    assert not flow.pending and session.closed
    now[0] += 60
    session.responses = [init(), {'result':'OK','redirect':URL}, {'result':'OK'}]
    flow.start('a', EMAIL, PASSWORD)
    now[0] += 600
    assert '没有有效' in flow.submit('a','123456')
    assert session.closed and not flow.pending


def test_lost_response_is_not_automatically_retried():
    flow, client, session, _ = setup_flow([init(), requests.Timeout('synthetic')])
    with pytest.raises(HirobaError):
        flow.start('a', EMAIL, PASSWORD)
    assert len(session.calls) == 2 and session.closed
    assert len(client._login_attempt_modes()) == 1


def test_bad_credentials_do_not_make_requests():
    flow, _, session, _ = setup_flow([])
    with pytest.raises(ValueError):
        flow.start('a', EMAIL, '')
    assert not session.calls and not flow.pending
