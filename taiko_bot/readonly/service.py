"""Loopback-only ASGI entry point for resolve_chart. No Bot startup or settings."""
import asyncio
import hmac
import json
import os
import re
from pathlib import Path

from .envelope import failure, json_bytes
from .resolve import Resolver

ROUTE = '/internal/v1/taiko-readonly/tools/resolve_chart'
LIMIT = 4096
COURSES = ('Easy', 'Normal', 'Hard', 'Oni', 'Edit')


def validate(args):
    if not isinstance(args, dict) or set(args) - {'query', 'songId', 'fileId', 'region', 'gameVersion', 'course', 'maxCandidates', 'offset'}:
        return False
    if len({'query', 'songId', 'fileId'} & args.keys()) != 1 or args.get('region') not in ('CN', 'JP', 'UNKNOWN'):
        return False
    if 'gameVersion' not in args or ('course' in args and args['course'] not in COURSES):
        return False
    version = args['gameVersion']
    if version is not None and (not isinstance(version, str) or not version.strip()):
        return False
    if 'query' in args:
        query = args['query']
        if not isinstance(query, str) or not query.strip() or len(query) > 256:
            return False
    elif 'fileId' in args:
        if not isinstance(args['fileId'], str) or not re.fullmatch(r'tja:[0-9a-f]{64}:[0-9a-f]{64}', args['fileId']):
            return False
    elif type(args['songId']) is not int or args['songId'] < 1:
        return False
    # The transport exposes text selectors only. Reject explicit locations and shell wrappers.
    for value in (args.get('query'), version):
        if isinstance(value, str):
            if any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in value):
                return False
            if re.search(r'^(?:/|~/|\.\.?/|[A-Za-z]:[\\/]|[\w+.-]+://|(?:ba)?sh\s+-c\s)|\$\(|`', value.lstrip()):
                return False
    limit = args.get('maxCandidates', 20)
    offset = args.get('offset', 0)
    return type(limit) is int and 1 <= limit <= 20 and type(offset) is int and 0 <= offset <= 1000000


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate key')
    return result


class Application:
    def __init__(self, resolver, token, groups=()):
        if not token or not token.isascii() or not token.isprintable() or any(c.isspace() for c in token):
            raise ValueError('A dedicated service Bearer token is required')
        self.credential = ('Bearer ' + token).encode('ascii')
        self.groups = frozenset(group.upper().encode('ascii') for group in groups
                                if re.fullmatch(r'[A-Fa-f0-9]{32}', group))
        self.resolver = resolver
        self.lock = asyncio.Lock()

    async def dispatch(self, scope, receive):
        headers = scope['headers']
        auth = [v for k, v in headers if k == b'authorization']
        if len(auth) != 1 or not hmac.compare_digest(auth[0], self.credential):
            return failure('UNAUTHORIZED', 'Service authentication required.', 401)
        # Only the authenticated gateway bridge sets these headers, never tool input.
        venue = [v for k, v in headers if k == b'x-taiko-venue']
        groups = [v.upper() for k, v in headers if k == b'x-taiko-group']
        if venue != [b'qqbot/group'] or len(groups) != 1 or groups[0] not in self.groups:
            return failure('FORBIDDEN', 'An allowlisted QQ group turn is required.', 403)
        if scope['path'] != ROUTE:
            return failure('INVALID_ARGUMENT', 'Unknown route.', 404)
        if scope['method'] != 'POST' or scope['query_string']:
            return failure('INVALID_ARGUMENT', 'Expected a POST with a JSON body.', 400)
        types = [v.partition(b';')[0].strip().lower() for k, v in headers if k == b'content-type']
        if types != [b'application/json']:
            return failure('INVALID_ARGUMENT', 'Expected application/json.', 400)
        body = bytearray()
        try:
            async with asyncio.timeout(5):
                while True:
                    event = await receive()
                    if event['type'] != 'http.request':
                        return failure('INVALID_ARGUMENT', 'Incomplete request.', 400)
                    chunk = event.get('body', b'')
                    if len(chunk) > LIMIT - len(body):
                        return failure('RESOURCE_LIMIT', 'Body exceeds limit.', 413)
                    body.extend(chunk)
                    if not event.get('more_body'):
                        break
            args = json.loads(body.decode('utf-8'), object_pairs_hook=unique_keys)
        except TimeoutError:
            return failure('TIMEOUT', 'Read timed out.', 504)
        except (ValueError, RecursionError):
            return failure('INVALID_ARGUMENT', 'Invalid JSON.', 400)
        if not validate(args):
            return failure('INVALID_ARGUMENT', 'Invalid resolve_chart arguments.', 400)
        if self.lock.locked():
            return failure('RATE_LIMITED', 'Resolver busy.', 429)
        async with self.lock:
            return await asyncio.to_thread(self.resolver.resolve, args)

    async def __call__(self, scope, receive, send):
        result = await self.dispatch(scope, receive)
        status = result['error']['httpStatus'] if result['error'] else 200
        await send(dict(type='http.response.start', status=status, headers=[
            (b'content-type', b'application/json; charset=utf-8'), (b'cache-control', b'no-store')]))
        await send(dict(type='http.response.body', body=json_bytes(result)))


def main():
    import uvicorn
    app = Application(Resolver(Path('/home/sigaer/taiko/songs'), Path('/home/sigaer/git/ESE_autosync'),
                               Path('/home/sigaer/taiko/assets/catalog_sources/ourtaiko')),
                      os.environ.get('TAIKO_READONLY_BEARER'), os.environ.get('TAIKO_READONLY_QQ_GROUPS', '').split(','))
    uvicorn.run(app, host='127.0.0.1', port=18794, proxy_headers=False, access_log=False,
                lifespan='off', ws='none', limit_concurrency=16, log_config=None)


if __name__ == '__main__':
    main()
