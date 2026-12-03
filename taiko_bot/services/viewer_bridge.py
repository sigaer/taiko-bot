"""Center-only, HTTPS service-to-service recommendation reads. Disabled without a token."""
import hmac
import os
from pathlib import Path
import re
import sqlite3

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from taiko_store.publication import PublicationError

from taiko_bot.portfolio.viewer_contract import detail, snapshot
from taiko_bot.portfolio.viewer_read import ViewerReader, ViewerReadError

MOUNT = '/internal/v1/recommendation-portfolios'
ACTION_V2 = 'application/vnd.taiko.portfolio-action.v2+json'
TOKEN_ENV = 'TAIKO_VIEWER_BRIDGE_TOKEN'


def authorize(request):
    token = os.environ.get(TOKEN_ENV, '')
    if (not re.fullmatch(r'[A-Za-z0-9_-]{32,256}', token) or
            token in (os.getenv('TAIKO_VIEWER_DEVELOPER_TOKEN'), os.getenv('TAIKO_BOT_SERVICE_TOKEN'))):
        raise ViewerReadError(503, 'BRIDGE_DISABLED', 'Viewer bridge is not configured.')
    # ASGI scheme must come from TLS or a specifically trusted TLS proxy.
    # Never trust arbitrary X-Forwarded-Proto headers here.
    if request.scope.get('scheme') != 'https':
        raise ViewerReadError(403, 'HTTPS_REQUIRED', 'HTTPS is required.')
    headers = request.headers.getlist('authorization')
    match = re.fullmatch(r'Bearer ([A-Za-z0-9_-]{32,256})', headers[0], re.I) if len(headers) == 1 else None
    if not match or not hmac.compare_digest(token, match[1]):
        raise ViewerReadError(401, 'UNAUTHORIZED', 'A dedicated Viewer bridge credential is required.')


def _error(error):
    headers = {'WWW-Authenticate': 'Bearer realm="taiko-viewer-bridge"'} if error.status == 401 else {}
    return JSONResponse({'error': {'code': error.code, 'message': error.message}},
                        status_code=error.status, headers=headers)


def create_app(reader=None):
    app = FastAPI(title='Taiko Viewer Bridge', docs_url=None, redoc_url=None, openapi_url=None)

    def current_reader():
        if reader is not None:
            return reader
        root = os.getenv('TAIKO_R21_STATE')
        if not root:
            raise ViewerReadError(503, 'BRIDGE_DISABLED', 'Recommendation storage is not configured.')
        center = Path(os.getenv('TAIKO_CENTER_ROOT', '/home/sigaer/taiko'))
        return ViewerReader(root, os.getenv('TAIKO_USERDATA_DIR') or center / 'userdata', center / 'songs')

    @app.middleware('http')
    async def guard(request: Request, call_next):
        try:
            authorize(request)
            response = await call_next(request)
        except ViewerReadError as error:
            response = _error(error)
        except (OSError, sqlite3.Error, PublicationError, ValueError, TypeError, KeyError, PermissionError):
            response = _error(ViewerReadError(503, 'READ_UNAVAILABLE', 'Verified recommendation data is unavailable.'))
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Vary'] = 'Authorization, Accept'
        return response

    @app.get('/{taiko_id}/current')
    def current(taiko_id: str, request: Request):
        return snapshot(current_reader().read(taiko_id, lambda: authorize(request)))

    @app.get('/{taiko_id}/batches/{batch_id}/actions/{action_id}')
    def action(taiko_id: str, batch_id: str, action_id: str, request: Request):
        if not re.fullmatch(r'[a-f0-9]{32}', batch_id) or not re.fullmatch(r'[a-f0-9]{64}', action_id):
            raise ViewerReadError(400, 'INVALID_ID', 'Invalid batch or action identity.')
        if request.headers.get('accept') == ACTION_V2:
            value = current_reader().read(taiko_id, lambda: authorize(request), batch_id=batch_id,
                                          action_id=action_id, evidence=True)
            return JSONResponse(value, media_type=ACTION_V2)
        return detail(batch_id, current_reader().read(taiko_id, lambda: authorize(request),
                                                    batch_id=batch_id, action_id=action_id))

    return app



def create_center_app():
    """ASGI entry for the dedicated loopback TLS listener, independent of Bot adapters."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount(MOUNT, create_app())
    return app
