"""DA2 launch of the two pre-migration, loopback-only read contracts."""
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import socket
import sys

from da2.ops.resident import check_identity


def targets(listener):
    from taiko_bot.services.sync_dispatch_server import SyncDispatchHandler
    from da2.control import targets as read_targets

    # Fail explicitly if this release has no published targets. The original
    # handler rereads control.sync_target for each /health and /targets call.
    read_targets()
    with ThreadingHTTPServer(listener.getsockname(), SyncDispatchHandler, bind_and_activate=False) as server:
        server.socket.close()
        server.socket = listener
        server.serve_forever()


def portfolio(listener):
    import uvicorn
    from taiko_bot.services.viewer_bridge import create_center_app

    directory = Path(os.environ['CREDENTIALS_DIRECTORY'])
    # Keep the dedicated TLS/Bearer contract. No proxy forwarding headers,
    # filesystem score source, application adapter or interactive Bot startup.
    config = uvicorn.Config(create_center_app(), ssl_certfile=str(directory / 'bridge.crt'),
                            ssl_keyfile=str(directory / 'bridge.key'), access_log=False,
                            proxy_headers=False, workers=1)
    uvicorn.Server(config).run(sockets=[listener])


def main():
    role = sys.argv[1]
    handler, port = {'worker': (portfolio, 37565), 'sync': (targets, 3102)}[role]
    check_identity(role)
    if os.environ.get('LISTEN_PID') != str(os.getpid()) or os.environ.get('LISTEN_FDS') != '1':
        raise SystemExit('This service requires its systemd socket')
    with socket.socket(fileno=3) as listener:
        if listener.getsockname() != ('127.0.0.1', port):
            raise SystemExit('Unexpected private listener')
        handler(listener)


if __name__ == '__main__':
    main()
