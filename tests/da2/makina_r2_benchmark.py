"""One comparable PostgreSQL request sequence for main and the three candidate rounds. Opt-in:

    pytest -s 'tests/da2/makina_r2_benchmark.py::test_version[original]'      (then round1, round2, current)

On a shared machine ::test_side_by_side alternates between all four, so that the load is the same for each.
::test_callers[...] prints which code opens the sessions of one repeated home request, and a profile, instead.

Every version runs alone, in its own source export and its own empty database on the private cluster. The same
benchmark file is copied into each export, so nothing here may need a feature that the older trees lack.
"""
import asyncio
from collections import Counter, defaultdict
from contextlib import contextmanager
import functools
import gc
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from time import perf_counter
import traceback

import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2_cost import _analyze, _pad, _read_cost, _touched

pytestmark = pytest.mark.skipif(not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = dict(original='7aa8c76a33b20995c3b304ce87889216bb20e83f',
                round1='a45b74c1f4ebf4a3879697ee1aec7d39438849f4',
                round2='75a11b2e8a744ae8d4747c679b8f0b3a68f9d6e7', current=None)
SHARED = ('tests/da2/makina_r2_benchmark.py', 'tests/da2/test_makina_r2_cost.py', 'tests/makina/r2_performance.py')
CHILD = 'MAKINA_BENCHMARK_CHILD'
TURNS = 'MAKINA_BENCHMARK_TURN'
PEERS = 4
NOW = 1799114400  # 2027-01-05 Shanghai, inside the shared release window.


def _command(version, tmp_path, **extra):
    """The source export, the empty database and the process arguments of one version."""
    import psycopg2

    source = ROOT
    if VERSIONS[version]:
        source = tmp_path / version
        source.mkdir()
        archive = subprocess.run(['git', '-C', str(ROOT), 'archive', VERSIONS[version]], check=True, capture_output=True)
        subprocess.run(['tar', '-x', '-C', str(source)], input=archive.stdout, check=True)
        for name in SHARED:
            shutil.copy(ROOT / name, source / name)
    # Each tree installs its own migrations. They can never share a database.
    name = f'da2_bench_{version}_test'
    conn = psycopg2.connect(host=os.environ['DA2_TEST_SOCKET'], port=int(os.environ['DA2_TEST_PORT']),
                            dbname=os.environ['DA2_TEST_DB'], user='da2_admin')
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(f'DROP DATABASE IF EXISTS {name}')
            cur.execute(f'CREATE DATABASE {name}')
    finally:
        conn.close()
    path = [str(source), str(source / 'packages/taiko-application/src')]
    path += [p for p in os.getenv('PYTHONPATH', '').split(os.pathsep) if p and not Path(p).is_relative_to(ROOT)]
    env = dict(os.environ, DA2_TEST_DB=name, PYTHONPATH=os.pathsep.join(path), **{CHILD: version}, **extra)
    return dict(args=[sys.executable, '-B', '-m', 'pytest', '-p', 'no:cacheprovider', '-q', '-s',
                      'tests/da2/makina_r2_benchmark.py', '-k', 'compare_home'], cwd=source, env=env, text=True)


def _until_turn(child):
    for line in child.stdout:
        if line.strip().endswith(TURNS):
            return True
        print(line, end='')
    return False


def _run(version, tmp_path, **extra):
    done = subprocess.run(capture_output=True, **_command(version, tmp_path, **extra))
    print(done.stdout[-20000:])
    assert done.returncode == 0, done.stderr[-2000:]
    assert '1 passed' in done.stdout


@pytest.mark.skipif(CHILD in os.environ, reason='already inside one version')
@pytest.mark.parametrize('version', VERSIONS)
def test_version(version, tmp_path):
    _run(version, tmp_path)


@pytest.mark.skipif(CHILD in os.environ, reason='already inside one version')
def test_side_by_side(tmp_path):
    """The same measurement on a busy machine: only one version runs at any time, in short alternating turns."""
    active = {}
    try:
        for version in VERSIONS:
            # Preparation is serial as well. Each child stops at its first turn.
            active[version] = subprocess.Popen(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                               **_command(version, tmp_path, **{TURNS: '1'}))
            assert _until_turn(active[version]), version
        while active:
            for version, child in tuple(active.items()):
                child.stdin.write('go\n')
                child.stdin.flush()
                if not _until_turn(child):
                    assert child.wait() == 0, version
                    del active[version]
    finally:
        for child in active.values():
            child.kill()
            child.wait()


@pytest.mark.skipif(CHILD in os.environ, reason='already inside one version')
@pytest.mark.parametrize('version', VERSIONS)
def test_callers(version, tmp_path):
    _run(version, tmp_path, MAKINA_BENCHMARK_TRACE='1')


def _caller():
    # The nearest business frames, without the session plumbing under them.
    frames = [f for f in traceback.extract_stack() if ('/taiko_bot/' in f.filename or '/da2/' in f.filename
              or '/taiko_store/' in f.filename) and '/tests/' not in f.filename]
    names = [f'{Path(f.filename).stem}.{f.name}' for f in frames
             if Path(f.filename).stem not in ('db', 'runtime', 'request_timing')]
    return ' < '.join(reversed(names[-4:]))


@contextmanager
def _count_calls(monkeypatch, counts, callers=None):
    """Count sessions and cursor calls, including lab connection checks, without retaining any SQL."""
    import psycopg2
    from psycopg2.extensions import cursor

    lock = threading.Lock()

    class Meter(cursor):
        def execute(self, query, *args, **kwargs):
            with lock:
                counts['execute'] += 1
                if callers is not None:
                    callers[_caller()]['execute'] += 1
            return super().execute(query, *args, **kwargs)

        def executemany(self, query, *args, **kwargs):
            with lock:
                counts['executemany'] += 1
            return super().executemany(query, *args, **kwargs)

    connect = psycopg2.connect

    def metered(*args, **kwargs):
        with lock:
            counts['connections'] += 1
            if callers is not None:
                callers[_caller()]['connections'] += 1
        return connect(*args, cursor_factory=Meter, **kwargs)

    with monkeypatch.context() as hook:
        hook.setattr(psycopg2, 'connect', metered)
        yield


class _Pool:
    """Keep verified lab connections, as production does. Transactions, roles and run checks stay per session."""

    def __init__(self, monkeypatch):
        from da2 import db as lab
        self.idle, self.open, self.lock, self.original = [], [], threading.Lock(), lab.laboratory
        self.hook = monkeypatch

    @contextmanager
    def lease(self):
        with self.lock:
            conn = self.idle.pop() if self.idle else None
        if conn is None:
            owner = self.original()
            conn = owner.__enter__()
            with self.lock:
                self.open.append(owner)
        try:
            yield conn
        finally:
            conn.rollback()
            with self.lock:
                self.idle.append(conn)

    @contextmanager
    def active(self):
        from da2 import db as lab
        with self.hook.context() as hook:
            hook.setattr(lab, 'laboratory', self.lease)
            yield

    def close(self):
        for owner in self.open:
            owner.__exit__(None, None, None)


def _turn():
    """Side by side, every version works only while the parent lets it, a few requests at a time."""
    if TURNS in os.environ:
        print(TURNS, flush=True)
        assert sys.stdin.readline()


async def _inline(function, *args, **kwargs):
    return function(*args, **kwargs)


async def _profile(monkeypatch, pool, send):
    """Where the processor time of a repeated home request goes, with its worker steps on this thread."""
    import cProfile
    import pstats
    profile = cProfile.Profile()
    with monkeypatch.context() as hook, pool.active():
        hook.setattr(asyncio, 'to_thread', _inline)
        for _ in range(3):
            await send()
        profile.enable()
        for _ in range(10):
            await send()
        profile.disable()
    for order in ('tottime', 'cumtime'):
        pstats.Stats(profile).strip_dirs().sort_stats(order).print_stats(45)
    return {}


def _forget():
    """What a restarted process has not loaded yet: every memo of the application itself."""
    for item in gc.get_objects():
        if isinstance(item, functools._lru_cache_wrapper) and (getattr(item, '__module__', '') or '').startswith(
                ('taiko_bot', 'da2', 'taiko_store', 'sakura_taiko_core')):
            item.cache_clear()
    from da2 import catalog
    catalog._slim_pair = None


@pytest.mark.skipif(CHILD not in os.environ, reason='run through test_version')
def test_compare_home(score_contracts, db, world, monkeypatch, tmp_path):  # noqa: F811
    import experience
    from experience import World, iso
    from r2_performance import summary
    from taiko_bot.makina import goal_rewards
    from taiko_bot.makina.presentation.image import available_font, render_text_image
    from taiko_bot.makina.reward_weeks import WEEK, week_start
    from taiko_bot.makina.service import handle_text
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding

    started = perf_counter()
    w = world()
    w.now = NOW
    w.publish(w.now - 15)
    conn, run = db
    week = week_start(w.now)
    assert goal_rewards.table(week)
    font = available_font('/unused')
    visits = 'request_key' in inspect.signature(handle_text).parameters
    scoped = 'conversation' in inspect.signature(handle_text).parameters
    counter = 0

    async def send(command='makina', *, png=False, who=w):
        nonlocal counter
        counter += 1
        keys = dict(request_key=f'bench/{counter}') if visits else {}
        if scoped:
            keys['conversation'] = 'lab'
        delivered = 0

        async def receive(reply, verify):
            nonlocal delivered
            if png:
                await asyncio.to_thread(render_text_image, reply, font)
            verify()
            delivered += 1

        start = perf_counter()
        await handle_text(who.fx.actor, command, who.fx.reader, who.engine, None,
                          send_rendered=receive, clock=lambda: who.now, **keys)
        elapsed = 1000 * (perf_counter() - start)
        assert delivered == 1
        return elapsed

    def play(who, songs, score):
        who.now += 120
        for row in who.rows:
            if row['song_no'] in songs:
                row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1,
                           high_score=score, update_datetime=iso(who.now - 20))
        who.publish(who.now - 5)

    def peer(number):
        """Another player on the same released catalog, for requests that do not wait for one account."""
        class Fixture(experience.NativeFixture):
            def __init__(self, path, player='10001', source='wahlap'):
                super().__init__(path, str(20000 + number), source)
                self.actor = f'onebot_v11:{200000 + number}'
        mutate_bot_binding(f'onebot_v11:{200000 + number}', 'upsert', value=str(20000 + number), source='wahlap',
                           connection_factory=None)
        folder = tmp_path / f'peer{number}'
        folder.mkdir()
        with monkeypatch.context() as hook:
            hook.setattr(experience, 'NativeFixture', Fixture)
            other = World(folder, delivered=False)
            other.fx.songs.rename(folder / 'hidden-catalog')
            other.deliver()
            other.now = NOW
            other.publish(other.now - 15)
        return other

    pool = _Pool(monkeypatch)

    async def cost(**options):
        counts = Counter()
        with _count_calls(monkeypatch, counts):
            for _ in range(3):
                await send(**options)
        assert counts['connections'] and counts['execute']
        return {key: round(n / 3, 1) for key, n in counts.items()}

    async def repeat(n, **options):
        values = []
        for i in range(n):
            if i % 4 == 0:
                _turn()
            values.append(await send(**options))
        return summary(values)

    async def measure():
        result = {}
        for _ in range(3):
            await send()
        await send(png=True)
        with pool.active():
            for _ in range(3):
                await send()
            result['text'] = await repeat(31)
            result['png'] = await repeat(11, png=True)
        result['text_new_connections'] = await repeat(11)
        result['calls'] = await cost()
        with _read_cost(monkeypatch) as plans:
            await send()
        assert plans
        result.update(growth_reads=len(plans),
                      blocks=sum(p['Plan']['Shared Hit Blocks'] + p['Plan']['Shared Read Blocks'] for p in plans),
                      max_rows=max(s[0] for p in plans for s in _touched(p['Plan'])))
        return result

    async def cold():
        values = []
        with pool.active():
            for i in range(9):
                if i % 3 == 0:
                    _turn()
                _forget()
                values.append(await send())
        counts = Counter()
        _forget()
        with _count_calls(monkeypatch, counts):
            await send()
        return dict(time=summary(values), calls=dict(counts))

    async def changed():
        first, again, counts = [], [], Counter()
        score = 900000
        with pool.active():
            for i in range(13):
                if i % 3 == 0:
                    _turn()
                score += 100
                play(w, {10}, score)
                first.append(await send())
                again.append(await send())
        for _ in range(3):
            score += 100
            play(w, {10}, score)
            with _count_calls(monkeypatch, counts):
                await send()
        return dict(first=summary(first), again=summary(again),
                    calls={key: round(n / 3, 1) for key, n in counts.items()})

    async def concurrent():
        players = [peer(n) for n in range(PEERS)]
        for who in players:
            await send(who=who)
        with pool.active():
            values = []
            for i in range(12):
                if i % 3 == 0:
                    _turn()
                values += await asyncio.gather(*(send(who=who) for who in players))
            burst = []
            for i in range(6):
                if i % 3 == 0:
                    _turn()
                burst += await asyncio.gather(*(send() for _ in range(PEERS)))
        return dict(players=summary(values), one_player=summary(burst))

    async def exercise():
        await send()
        for songs, score in [({2}, s) for s in range(820100, 820800, 100)] + [({2, 16}, 945000), ({10}, 900000)]:
            play(w, songs, score)
            await send('makina 结算')
        for _ in range(8):
            await send()
        if os.getenv('MAKINA_BENCHMARK_TRACE'):
            callers, totals = defaultdict(Counter), Counter()
            with _count_calls(monkeypatch, totals, callers):
                await send()
            for name, n in sorted(callers.items(), key=lambda row: -row[1]['execute']):
                print(f"{n['connections']:4} {n['execute']:4}  {name}")
            print(dict(totals))
            return await _profile(monkeypatch, pool, send)
        _analyze(conn, visits=visits)
        result = dict(version=os.environ[CHILD], visits=visits, small=await measure(), cold=await cold(),
                      concurrent=await concurrent(), change=await changed())
        _pad(conn, run, 30_000, week - 4 * WEEK, visits=visits, player=w.fx.player)
        result['large'] = await measure()
        with conn, conn.cursor() as cur:
            # A settlement reads one row per chart ever practised. Those rows are padding without a
            # score, so they cannot be settled. The long event, reward, goal and visit history stays.
            cur.execute("DELETE FROM growth.practice_observation WHERE run_id=%s AND chart LIKE 'old/%%'", (run,))
        result['change_large'] = await changed()
        return result

    try:
        report = asyncio.run(exercise())
    finally:
        pool.close()
    report['seconds'] = round(perf_counter() - started, 1)
    print(json.dumps(report, sort_keys=True, ensure_ascii=False))
    assert not w.path.exists()
