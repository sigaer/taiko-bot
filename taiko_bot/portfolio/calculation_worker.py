"""One reusable calculation interpreter, kept separate from the Bot's globals."""
import atexit
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
from threading import Lock
from time import monotonic

from .bot import PUBLIC_FILES
from .public_materials import revision as material_revision


class CalculationError(subprocess.SubprocessError):
    pass


def public_revision(root, songs):
    """Restart on public changes, including host adapters' older mtime caches."""
    root, songs = Path(root).absolute(), Path(songs).absolute()
    config_path = root / 'inputs/catalog.json'
    from .inputs import read
    config = read(config_path)
    paths = [config_path, root / 'catalog-material.jsonl.gz']
    paths.extend(songs / name for name in (*PUBLIC_FILES, 'song_score.json',
                                         'taiko_goku_all_levels_stream.json'))
    paths.extend(Path(config[k]) for k in ('structureIndex', 'rhythm') if config.get(k))
    def revision(path):
        try:
            return material_revision(path)
        except FileNotFoundError:
            return None
    return str(root), str(songs), tuple((str(p), revision(p)) for p in paths)


class CalculationWorker:
    def __init__(self):
        self.process = None
        self.revision = None
        self.lock = Lock()

    def _close(self):
        process, self.process = self.process, None
        self.revision = None
        if process is not None:
            if os.name == 'posix':
                # start_new_session gives us a private group. The leader can
                # already be dead while its scoring children still hold stdout.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            elif process.poll() is None:
                process.kill()
            process.wait()
            process.stdin.close()
            process.stdout.close()

    def close(self):
        with self.lock:
            self._close()

    def command(self):
        code_root = Path(__file__).resolve().parents[2]
        loader = ("import runpy,sys;sys.path.insert(0,sys.argv[1]);"
                  "runpy.run_module('taiko_bot.portfolio.worker',run_name='__main__')")
        return [sys.executable, '-I', '-B', '-u', '-c', loader, str(code_root), '--serve']

    def _start(self, revision):
        self._close()
        self.process = subprocess.Popen(self.command(),
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0,
                                        start_new_session=os.name == 'posix')
        self.revision = revision

    @staticmethod
    def _wait(process, selector, deadline, timeout):
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired('recommendation worker', timeout)
            if selector.select(min(remaining, 0.5)):
                return
            # A forked child can keep the pipe open after a fatal worker exit.
            if process.poll() is not None:
                raise CalculationError('recommendation worker exited during calculation')

    def calculate(self, request, *, timeout=900):
        # Includes pipe writes and reads: a stopped worker cannot block forever.
        with self.lock:
            # A foreground request may have already started this same worker.
            if request.get('public_only') and self.process is not None and self.process.poll() is None:
                return False
            revision = public_revision(request['root'], request['songs'])
            if self.process is None or self.process.poll() is not None or revision != self.revision:
                self._start(revision)
            process = self.process
            deadline = monotonic() + timeout
            try:
                payload = memoryview((json.dumps(request, ensure_ascii=False, allow_nan=False) + '\n').encode())
                os.set_blocking(process.stdin.fileno(), False)
                os.set_blocking(process.stdout.fileno(), False)
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdin, selectors.EVENT_WRITE)
                    while payload:
                        self._wait(process, selector, deadline, timeout)
                        try:
                            payload = payload[os.write(process.stdin.fileno(), payload):]
                        except BlockingIOError:
                            continue
                    selector.unregister(process.stdin)
                    selector.register(process.stdout, selectors.EVENT_READ)
                    output = bytearray()
                    while not output.endswith(b'\n'):
                        self._wait(process, selector, deadline, timeout)
                        try:
                            block = os.read(process.stdout.fileno(), 1 << 20)
                        except BlockingIOError:
                            continue
                        if not block:
                            raise CalculationError('recommendation worker exited without a result')
                        output.extend(block)
                response = json.loads(output)
                if response.get('ok') is not True:
                    raise CalculationError('recommendation calculation failed')
                if public_revision(request['root'], request['songs']) != revision:
                    raise CalculationError('public recommendation inputs changed during calculation')
                return response['material']
            except BaseException:
                self._close()
                raise


_worker = CalculationWorker()
atexit.register(_worker.close)


def calculate(request):
    return _worker.calculate(request)


def warm_public(root, songs):
    """Prime one DA2 interpreter, without an account, score or batch."""
    from . import policy
    if 'TAIKO_DA2_RUN_ID' not in os.environ or policy.selected() != policy.R3:
        return False
    ready = _worker.calculate(dict(root=str(root), songs=str(songs),
                                   policy=policy.R3, public_only=True), timeout=60)
    if ready:
        # The shelf and sheet templates are consumed by the Bot, outside the
        # calculation subprocess. Both caches are keyed by public revisions.
        from .inputs import shelf
        from .sheet_image import warm_templates
        shelf(Path(songs), policy.R3)
        warm_templates()
    return ready
