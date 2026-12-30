"""Portal-only Bandai login. It never contacts Donder Hiroba or a score store."""
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

from bs4 import BeautifulSoup

from .client import (HirobaClient, HirobaError, _apply_login_response_cookies,
                     _check_login_redirect, _cookie_json_from_session,
                     _resolve_passkey_oauth_url)
from .otp import EmailChallenge

PORTAL_OAUTH_URL = ('https://www.bandainamcoid.com/v2/oauth2/auth?'
                    + urlencode(dict(back='v3', client_id='idportal', scope='JpGroupAll',
                                     redirect_uri='https://www.bandainamcoid.com/portal/accountPortal', text='')))
API = 'https://account-api.bandainamcoid.com/v3/'


def portal_url(url):
    parsed = urlparse(url)
    if (parsed.scheme != 'https' or parsed.hostname not in ('account.bandainamcoid.com', 'www.bandainamcoid.com')
            or parsed.port not in (None, 443) or parsed.username or parsed.password):
        raise HirobaError('Unexpected Bandai portal redirect')
    return url


class BandaiEmailChallenge(EmailChallenge):
    def complete(self, redirect):
        return self.client.complete_login(redirect)


class BandaiClient(HirobaClient):
    LOGIN_CLIENT_ID = 'idportal'
    OAUTH_URL = PORTAL_OAUTH_URL
    LOGIN_FIELDS = {'retention': '0', 'env_info': '{"mobile":false,"platform":"Windows"}'}
    LOGIN_ORIGIN = 'https://account.bandainamcoid.com'
    LOGIN_REFERER = 'https://account.bandainamcoid.com/login.html?client_id=idportal'

    def _login_cookies(self):
        return _cookie_json_from_session(self.session)

    def _login_attempt_modes(self):
        # A lost response may already have sent email. Let the user retry explicitly.
        return [self._session_mode]

    def _warmup_bandainamco_session(self):
        # The portal's frontend updates redirect_uri from login/init before idpw.
        self.OAUTH_URL = PORTAL_OAUTH_URL
        params = dict(client_id='idportal', redirect_uri=self.OAUTH_URL, customize_id='',
                      language='zh-cn', prompt='login', backto='',
                      cookie=_cookie_json_from_session(self.session))
        response = self.session.get(API + 'login/init', params=params,
                                    headers={'Referer': 'https://account.bandainamcoid.com/login.html',
                                             'X-Requested-With': 'XMLHttpRequest'},
                                    timeout=self.timeout, allow_redirects=False)
        response.raise_for_status()
        value = response.json()
        if (not isinstance(value, dict) or value.get('input_error')
                or str(value.get('result', '')).upper() != 'OK'):
            raise HirobaError('Bandai login initialization failed')
        _apply_login_response_cookies(self.session, value.get('cookie') or {})
        redirect = (value.get('data') or {}).get('redirect_uri')
        if redirect:
            self.OAUTH_URL = portal_url(redirect)

    def _resolve_login_redirect(self, redirect_url):
        portal_url(redirect_url)
        _check_login_redirect(redirect_url)
        return redirect_url

    def login(self, email, password):
        redirect = self._login_to_bandainamco(email, password)
        return self.complete_login(redirect)

    def complete_login(self, redirect):
        location = redirect
        for _ in range(12):
            portal_url(location)
            _check_login_redirect(location)
            parsed = urlparse(location)
            if parsed.path.endswith('/passkeyInfo.html'):
                # Continue from the optional passkey setup notice using its Next button.
                if parse_qs(parsed.query).get('client_id') != ['idportal']:
                    raise HirobaError('Unexpected portal client')
                location = _resolve_passkey_oauth_url(self.session, location)
                continue
            response = self.session.get(location, timeout=self.timeout, allow_redirects=False)
            response.raise_for_status()
            if response.status_code in (301, 302, 303, 307, 308):
                next_url = response.headers.get('Location')
                if not next_url:
                    raise HirobaError('Missing portal redirect')
                location = urljoin(location, next_url)
                continue
            if response.status_code != 200:
                raise HirobaError('Incomplete portal login')
            return self.verify_account()
        raise HirobaError('Too many portal redirects')

    def verify_account(self):
        # user/index is a sensitive profile page: even an authenticated account
        # can be sent to reauth.html. Confirm the ordinary signed-in portal.
        response = self.session.get('https://www.bandainamcoid.com/portal/accountPortal',
                                    timeout=self.timeout, allow_redirects=False)
        response.raise_for_status()
        if response.status_code != 200:
            raise HirobaError('Portal account is not authenticated')
        dom = BeautifulSoup(response.text, 'html.parser')
        nickname = dom.select_one('.headerPortal-userNickname #index-nickname-d')
        logout = dom.select_one('.headerPortal-logoutSetting form[action="/v2/oauth2/logout"]')
        if not nickname or not nickname.get_text(strip=True) or not logout:
            raise HirobaError('Portal account is not authenticated')
        return True
