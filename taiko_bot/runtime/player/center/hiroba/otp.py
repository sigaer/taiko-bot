"""Continue an upstream email challenge on its original requests session."""
from urllib.parse import parse_qs, urlparse

from .client import (DEFAULT_UA, HirobaError, _apply_login_response_cookies,
                     _cookie_json_from_session, _resolve_oauth_start_url, _complete_hiroba_oauth)
from .parser import parse_profile


class InvalidOtp(HirobaError):
    pass


class EmailChallenge:
    def __init__(self, client, url, identity=None):
        parsed = urlparse(url)
        if (parsed.scheme != 'https' or parsed.hostname != 'account.bandainamcoid.com'
                or parsed.path != '/loginOtp.html' or parsed.port not in (None, 443)
                or parsed.username or parsed.password):
            raise HirobaError('Unexpected verification page')
        query = parse_qs(parsed.query, keep_blank_values=True)
        if query.get('mode', [''])[0] == 'fa':
            raise HirobaError('Account registration is not supported')
        self.client, self.url, self.identity = client, url, identity
        self.params = {key: query.get(key, [''])[0] for key in
                       ('client_id', 'redirect_uri', 'backto', 'customize_id', 'already', 'shortcut', 'prompt')}
        if self.params['client_id'] != getattr(client, 'LOGIN_CLIENT_ID', 'nbgi_taiko'):
            raise HirobaError('Unexpected verification client')

    def _request(self, endpoint, *, otp=None):
        params = dict(self.params, language='zh-cn', cookie=_cookie_json_from_session(self.client.session))
        headers = {'User-Agent': DEFAULT_UA, 'Referer': self.url,
                   'Origin': 'https://account.bandainamcoid.com', 'X-Requested-With': 'XMLHttpRequest'}
        url = 'https://account-api.bandainamcoid.com/v3/login/' + endpoint
        if otp is None:
            response = self.client.session.get(url, params=params, headers=headers,
                                               timeout=self.client.timeout, allow_redirects=False)
        else:
            # Match getEnvInfo() for the existing DEFAULT_UA sent above.
            params.update(otp=otp, skip_check='0', env_info='{"mobile":false,"platform":"Windows"}')
            response = self.client.session.post(url, data=params, headers=headers,
                                                timeout=self.client.timeout, allow_redirects=False)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise HirobaError('Invalid verification response')
        _apply_login_response_cookies(self.client.session, data.get('cookie') or {})
        return data

    def prepare(self):
        data = self._request('otp')
        if data.get('input_error') or str(data.get('result', 'OK')).upper() != 'OK':
            raise HirobaError('Verification session unavailable')

    def submit(self, code):
        if not isinstance(code, str) or not code.isascii() or not code.isdecimal() or len(code) != 6:
            raise InvalidOtp('验证码应为 6 位数字。')
        data = self._request('otp_input', otp=code)
        if data.get('input_error') or str(data.get('result', 'OK')).upper() != 'OK':
            raise InvalidOtp('验证码未通过，请核对后重试。')
        redirect = data.get('redirect') or data.get('redirect_no-cache')
        if not isinstance(redirect, str) or not redirect:
            raise HirobaError('Verification returned no redirect')
        parsed = urlparse(redirect)
        if parsed.scheme != 'https' or parsed.hostname not in (
            'account.bandainamcoid.com', 'www.bandainamcoid.com', 'donderhiroba.jp'
        ) or parsed.port not in (None, 443) or parsed.username or parsed.password:
            raise HirobaError('Unexpected verification redirect')
        return self.complete(redirect)

    def complete(self, redirect):
        oauth = _resolve_oauth_start_url(self.client.session, redirect)
        token = _complete_hiroba_oauth(self.client.session, oauth, taiko_no=self.identity)
        self.client.set_token(token)
        profile = parse_profile(self.client.fetch_mypage())
        if profile.taiko_no != self.identity:
            raise HirobaError('Login card mismatch')
        return profile
