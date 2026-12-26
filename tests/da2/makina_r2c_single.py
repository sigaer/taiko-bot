"""Opt-in PG exercise of a single favourite, a full account, and many genuine-looking old PBs.

The synthetic archive is loaded in batches. It is not a substitute for the regular
end-to-end years replay. All measured requests go through the public service.
"""
import asyncio
from collections import Counter, defaultdict
from functools import wraps
import hashlib
import json
import os
from statistics import median
from time import perf_counter
from types import SimpleNamespace

import pytest

from makina_r2_benchmark import _Pool
from test_growth_postgres import db, execute, world  # noqa: F401
from test_makina_r2_cost import _read_cost, _touched

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")
CHART = "song:2:course:4"


def _seed(w, conn, run, count):
    """Load a historical prefix without waiting for 95,000 message exchanges.

    19 dated, distinct plays, the last of which also improves the score. Keep
    real per-edge proofs, keys, dates and monotone sequences, plus the matching
    SLIM snapshots. No synthetic reward purports to pay this old practice.
    """
    from psycopg2.extras import execute_values

    from da2.slim import repository
    from experience import iso
    from taiko_bot.makina import continuous_evidence, evidence, free_practice, ledger, practice_changes, practice_revision
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    assert 20 <= count <= 100000 and count % 20 == 0
    plays = count * 19 // 20
    w.now = ANCHOR + 1800
    song = dict(song_no=2, level=4, stage_cnt=8, clear_cnt=1, high_score=839000,
                best_score_rank=4, full_combo_cnt=0, dondaful_combo_cnt=0, crown='silver',
                update_datetime=iso(w.now - 180))
    w.rows = [song]
    w.publish(w.now - 30)
    assert execute(w)['settled'] == 0
    start = w.now
    player = w.fx.player
    with w.fx.reader.grant(w.fx.actor) as grant:
        previous = evidence.capture_many(grant, (CHART,))[CHART]
        identity = dict(player_id=player, source=grant.source, titles=grant.titles, raw_chart_ids=grant.raw_chart_ids,
                        ambiguous_charts=grant.ambiguous_charts, catalog_revision=grant.catalog_revision,
                        binding_observation=grant.binding_observation)
    with w.engine.ledger.transaction() as tx:
        # A pre-existing max-level profile. Do not set a profile balance independently of its ledger.
        assert ledger.credit(tx, player, dict(week=ANCHOR), w.engine.rules, 'LabOpening', 'lab/opening',
                             start, 'historical balance fixture', '{}', exp=8500, bond=150)

    def flush(cur, sources, events):
        execute_values(cur, """INSERT INTO da2_slim.score_snapshot(source_id,snapshot_key,kind,payload)
                       VALUES %s""", sources)
        repository._fill_content_hashes(cur, player, [s[1] for s in sources])
        execute_values(cur, """INSERT INTO growth.practice_event(run_id,player,chart,kind,event_key,publication,
                       grade,occurred_at,interval_start,interval_end,reward_week,spec,detail,observed_at)
                       VALUES %s""", events)
        sources.clear()
        events.clear()

    end = ANCHOR + 259 * WEEK - 1800
    sources, events = [], []
    with conn, conn.cursor() as cur:
        cur.execute("SELECT payload->'origin',kind FROM da2_slim.score_snapshot WHERE source_id=%s AND snapshot_key=%s",
                    (player, f"runtime:{previous['publication']}:current"))
        origin, kind = cur.fetchone()
        for key in ('source_digest', 'source_bytes', 'parent_object', 'request_hash', 'content_sha256', 'content_bytes'):
            origin.pop(key, None)
        for i in range(1, plays + 1):
            now = start + (end - start) * i // plays
            song.update(stage_cnt=song['stage_cnt'] + 1, clear_cnt=song['clear_cnt'] + 1, update_datetime=iso(now - 20))
            if i % 19 == 0:
                song['high_score'] += 10
            data = dict(songs=[song], _meta=dict(source='wahlap', source_account=player,
                                                merge_topology=[], synced_at=iso(now - 5)))
            token = hashlib.sha256(ledger.encode(data).encode()).hexdigest()
            pub, seq, parent = token[:32], previous['sequence'] + 1, previous['publication']
            snap = SimpleNamespace(**identity, publication_id=pub, sequence=seq, previous_publication_id=parent,
                                   score_object=token, current=data)
            current = evidence.capture_many(snap, (CHART,))[CHART]
            meta = dict(origin, commit_id=pub, parent=parent, sequence=seq, mtime_ns=now * 10**9,
                        ctime_ns=now * 10**9, source_digest=token, source_bytes=len(ledger.encode(data).encode()))
            sources.append((player, f'runtime:{pub}:current', kind, ledger.encode(dict(data=data, origin=meta))))
            play = free_practice.attendance(previous, current, start, now)
            assert play and play['occurred_at'] == now - 20 and play['delta'] == 1
            spec = free_practice.spec(snap, previous, current, play)
            growth = list(continuous_evidence.growth_facts(spec, previous, current, start, play))
            assert [name for name, _, _ in growth] == (['growth-pb'] if i % 19 == 0 else [])
            for name, actual, proof in [('play', spec, play), *growth]:
                key = practice_revision.key(CHART, name, None, proof)
                detail = dict(proof, previous_observation=previous, current_observation=current, practice_start=start)
                events.append((run, player, CHART, name, key, pub, proof['grade'], proof['occurred_at'],
                               proof['interval_start'], proof['interval_end'], proof['reward_week'],
                               ledger.encode(actual), ledger.encode(detail), now))
            if len(events) >= 500 or i == plays:
                flush(cur, sources, events)
            previous = current
        # Preserve the actual last receipt as a parent of today's live snapshot.
        w.now = end + 2400
        data['_meta']['synced_at'] = iso(w.now - 5)
        repository.write_publication(cur, player, commit_id=hashlib.sha256(b'live').hexdigest()[:32],
                                     sequence=seq + 1, parent=pub, current=data)
        cur.execute('ANALYZE growth.practice_event,da2_slim.score_snapshot')
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.transaction() as tx:
        assert grant.sequence == seq + 1
        # The account opens after the import, with its self-practice cursor caught
        # up. Derived counters, memories and chapters are rebuilt by the app.
        anchor = json.loads(practice_changes.cursor(tx, grant))
        practice_changes._save(tx, grant, w.now, anchor)
    return plays


def _compare_archives(w):
    """Compare every body and every ranked moment on the same snapshot."""
    from unittest.mock import patch
    from taiko_bot.makina import chapter_evidence, correspondence, ledger

    def full(rows, stages):
        return rows

    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
        periods = tx.execute("SELECT kind,start_at,end_at FROM makina_review WHERE player=? "
                             "AND kind IN ('week','month') ORDER BY start_at", (grant.player_id,)).fetchall()
        assert len(periods) == 2 * 6 * correspondence.CATCH_UP
        measured = defaultdict(list)
        for index, (kind, start, end) in enumerate(periods):
            rows, unsure = correspondence._collect(tx, grant.player_id, start, end)
            results = []
            paths = [('all', full), ('selected', chapter_evidence._highlight_sources)]
            for label, fn in paths if index % 2 else reversed(paths):
                with patch.object(chapter_evidence, '_highlight_sources', fn):
                    before = perf_counter()
                    result = correspondence._body(tx, grant, kind, rows, unsure, start, end, w.now,
                                                  grant.display_charts)
                    measured[kind, label].append((perf_counter() - before) * 1000)
                    results.append(ledger.encode(result))
            assert results[0] == results[1], (kind, start)
        for key, values in sorted(measured.items()):
            print('SINGLE_DIFFERENTIAL', *key, len(values), round(median(values), 2), flush=True)


async def _archive_pages(w, command):
    """Measure real archival commands, including successive catch-up batches."""
    from taiko_bot.makina import correspondence, features, progress_index
    player = w.fx.player

    def totals():
        with w.engine.ledger.snapshot() as tx:
            return tuple(tx.execute(f'SELECT count(*) FROM {table} WHERE player=?', (player,)).fetchone()[0]
                         for table in ('practice_event', 'reward', 'practice_target', 'practice_checklist'))

    before = totals()
    assert before[-2:] == (0, 1)
    for page in ('清单', '自主练习', '个人回忆', '成长对照', '回信', '月报', '季度', '周年'):
        durations = []
        for _ in range(6):
            w.now += 2
            durations.append(await command(page, screen=features.slugs()[page]))
        print('SINGLE_PAGE', page, 'first', round(durations[0], 2), 'next5',
              round(median(durations[1:]), 2), 'max', round(max(durations), 2), flush=True)
    assert totals() == before
    with w.engine.ledger.snapshot() as tx:
        for kind in ('week', 'month'):
            items = tx.execute('SELECT start_at FROM makina_review WHERE player=? AND kind=?',
                               (player, kind)).fetchall()
            assert len(items) == len({row[0] for row in items}) == 6 * correspondence.CATCH_UP
            print('SINGLE_ARCHIVE', kind, len(items), flush=True)
        assert progress_index.audit(tx, player, w.engine.rules, deep=True)
    _compare_archives(w)


def test_single_chart(world, db, monkeypatch):  # noqa: F811
    from experience import iso
    from taiko_bot.makina import keepsakes, progress_index, service, views
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK
    from taiko_bot.makina.shared_experience_evidence import verify as validate
    from taiko_bot.makina.shared_experience_query import _PERSONAL
    from taiko_bot.runtime.request_timing import RequestTrace

    n = int(os.getenv('R2C_SINGLE', '30000'))
    loops = int(os.getenv('R2C_SAMPLE', '5'))
    assert 1 <= loops <= 15
    w = world(self_selected=True)
    pool, request = _Pool(monkeypatch), 0
    player = w.fx.player
    started = perf_counter()
    plays = _seed(w, *db, n)
    print('SINGLE_SEED', n, round(perf_counter() - started, 3), flush=True)

    async def command(page='', *, screen=None):
        nonlocal request
        request += 1
        out = []

        async def receive(body, verify):
            verify()
            out.append(body)

        trace = RequestTrace(platform='onebot_v11', profile='center')
        before = perf_counter()
        with trace.activate():
            await service.handle_text(w.fx.actor, ('makina ' + page).rstrip(), w.fx.reader, w.engine, None,
                                      send_rendered=receive, clock=lambda: w.now,
                                      request_key=f'single/{request}', conversation='lab')
        elapsed = (perf_counter() - before) * 1000
        assert len(out) == 1 and out[0].card, page
        if screen is not None:
            assert out[0].screen and out[0].screen.page == screen, (page, out[0].card.title)
        if elapsed > 500:
            print('SINGLE_SLOW', request, page, round(elapsed, 2),
                  [(span['name'], round(span['duration_ms'], 1)) for span in trace.spans
                   if span['duration_ms'] > 100], flush=True)
        return elapsed

    # Separate the full Publication fixture from Makina's read-only lease.
    from da2.slim import repository
    calls, durations = Counter(), Counter()

    def meter(name):
        function = getattr(repository, name)

        @wraps(function)
        def timed(*args, **kwargs):
            before = perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                calls[name] += 1
                durations[name] += (perf_counter() - before) * 1000
        monkeypatch.setattr(repository, name, timed)

    for name in ('state_token', '_history_manifest', '_set_history_visibility'):
        meter(name)

    def publish(improve=True):
        nonlocal plays
        plays += 1
        w.now += 300
        row = w.rows[0]
        row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1,
                   high_score=row['high_score'] + 10 * int(improve), update_datetime=iso(w.now - 20))
        before = perf_counter()
        w.publish(w.now - 5)
        return (perf_counter() - before) * 1000

    async def explain(label, page=''):
        with _read_cost(monkeypatch) as plans:
            await command(page)
        probes = [s for p in plans for s in _touched(p['Plan']) if s[2] == 'practice_event']
        print('SINGLE_READ', label, len(plans), max(probes, default=None), 'touches', sum(s[0] for s in probes),
              'ms', round(sum(p['Execution Time'] for p in plans), 2), flush=True)
        if n >= 30000:
            assert plans and (probes or label == 'album'), label
            # The old archive can still be caught up in 1,000-record slices.
            # Goal display sees at most the few new rows since delivery.
            budget = 128 if label.startswith('goal-') or label == 'warm' else 1200
            assert max((probe[0] for probe in probes), default=0) <= budget, (label, probes)
        return probes

    def old_list(label, start, *, second=False, done=False):
        # An unfinished two-song checklist. The first entry was practised
        # repeatedly, the second was left open. This probe is transactional
        # and independent of the subsequent real add-and-complete flow.
        from taiko_bot.makina import memories

        class Reset(Exception):
            pass

        with pytest.raises(Reset), w.engine.ledger.transaction() as tx:
            charts = (CHART, 'song:4:course:4') if second else (CHART,)
            for pos, key in enumerate(charts, 1):
                tx.execute("""INSERT INTO practice_checklist(player,chart,position,role,origin,added_at)
                              VALUES(?,?,?,'free','qa@1',?)""", (player, key, pos, start))
            with _read_cost(monkeypatch) as plans:
                result = memories.finished_list(tx, player)
                assert (result is not None) == done
                if done and n >= 30000:
                    assert result == memories.on_day(ANCHOR)
            probes = [s for p in plans for s in _touched(p['Plan']) if s[2] == 'practice_event']
            print('SINGLE_OLD_LIST', label, max(probes, default=None), 'touches', sum(s[0] for s in probes),
                  'ms', round(sum(p['Execution Time'] for p in plans), 2), flush=True)
            if n >= 30000:
                assert probes and max(probe[0] for probe in probes) < 128, probes
            raise Reset()

    def mixed_scopes(issued):
        # A recently issued target can share a page with one from long ago.
        # Give each chart the same valid account scope.
        from taiko_bot.makina import evidence, practice_progress
        with w.fx.reader.grant(w.fx.actor) as grant:
            observed = evidence.capture_many(grant, (CHART,))[CHART]
        scopes = defaultdict(list)
        for chart, at in ((CHART, issued), ('song:4:course:4', ANCHOR)):
            key = (chart, at, observed['binding'], observed['source'], observed.get('rawChart'))
            scopes[key].append(dict(facts=set()))
        with w.engine.ledger.snapshot() as tx, _read_cost(monkeypatch) as plans:
            practice_progress._practice_kinds(tx, player, scopes)
        assert not any(row['facts'] for targets in scopes.values() for row in targets)
        probes = [s for p in plans for s in _touched(p['Plan']) if s[2] == 'practice_event']
        print('SINGLE_MIXED', max(probes, default=None), 'touches', sum(s[0] for s in probes),
              'ms', round(sum(p['Execution Time'] for p in plans), 2), flush=True)
        if n >= 30000:
            assert probes and max(probe[0] for probe in probes) < 128, probes

    async def run():
        with pool.active():
            print('SINGLE_OPEN', n, round(await command(), 1), flush=True)
            times, writes, repeat = [], [], []
            for _ in range(loops):
                calls.clear()
                durations.clear()
                writes.append(publish())
                print('SINGLE_FULL', round(writes[-1], 1), dict(calls),
                      {k: round(x, 1) for k, x in durations.items()}, flush=True)
                calls.clear()
                times.append(await command())
                repeat.append(await command())
                assert not calls, calls
            print('SINGLE_MEDIAN', loops, [round(median(s), 2) for s in (writes, times, repeat)], flush=True)
            await explain('warm')
            publish()
            await explain('new')
            await explain('own', '自主练习')
            await explain('history', '共同经历')
            await explain('album', '个人回忆')
            with w.engine.ledger.snapshot() as tx:
                point = tx.execute("SELECT MAX(id) FROM practice_event WHERE player=? AND kind='play'", (player,)).fetchone()[0]
            old_list('unfinished', ANCHOR + WEEK, second=True)
            old_list('recent', w.now)
            # An item added on the previous Sunday, before the calendar switches.
            old_list('overnight', ANCHOR - 1, done=True)
            await command(f'加入清单 自主 {point}')
            with w.engine.ledger.snapshot() as tx:
                assert tx.execute('SELECT chart FROM practice_checklist WHERE player=?', (player,)).fetchall() == [(CHART,)]
            publish(False)
            await explain('listed')
            await explain('checklist', '清单')
            publish()
            await explain('return')
            with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
                profile = views.profile_view(tx, player, w.engine.rules)
                assert profile['level'] == 30 and profile['bond_level'] == 10
                counts = dict(tx.execute('SELECT kind,count(*) FROM practice_event WHERE player=? GROUP BY kind', (player,)))
                assert counts == {'play': plays, 'growth-pb': n // 20 + loops + 2}
                slots = tx.execute('SELECT count(*) FROM weekly_reward_opportunity WHERE player=? AND week=?',
                                   (player, ANCHOR + 259 * WEEK)).fetchone()
                assert slots[0] == 1
                assert not tx.execute('SELECT 1 FROM practice_target WHERE player=?', (player,)).fetchone()
                assert progress_index.audit(tx, player, w.engine.rules, deep=True)
                for scope in (range(1, 21), range(n // 2 - 19, n // 2 + 1), range(n - 19, n + 1)):
                    rows = tx.execute(_PERSONAL + "e.id BETWEEN ? AND ?", (player, scope.start, scope.stop - 1)).fetchall()
                    assert len(rows) == 20 and all(validate(row, grant=grant, now=w.now, conn=tx) for row in rows)
                    from taiko_bot.makina import evidence, native_history
                    for row in rows:
                        if row['kind'] == 'growth-pb':
                            seen = json.loads(row['detail'])['current_observation']
                            view = grant._view.checkpoint(seen['sequence'], seen['publication'], seen['scoreObject'],
                                                          max_metadata_bytes=native_history.MAX_RECEIPT_BYTES)
                            snap = native_history.snapshot_for(grant, view)
                            actual = evidence.capture_many(snap, [CHART])[CHART]
                            for k in ('record', 'syncedAt', 'lastPlayAt', 'publication', 'parent', 'rawChart'):
                                assert actual[k] == seen[k]
                print('SINGLE_CHECKED', n, counts, 'back', keepsakes._load(tx, player)['back'], flush=True)
            if os.getenv('R2C_ARCHIVE_PAGES'):
                assert n >= 200, 'need at least 24 practiced weeks for six batches of letters'
                await _archive_pages(w, command)

            # A fresh target on a chart practised for years. Nothing since
            # issue, then a different song, then a stalled play and a PB.
            from test_r2b_goals import score
            w.now += 120
            w.fx.offer([score(2, w.rows[0]['high_score'] + 1000)])
            w.deliver()
            await command()
            await explain('goal-first', '任务')
            issued = w.now
            w.now += 300
            w.rows.append(dict(w.rows[0], song_no=3, stage_cnt=1, clear_cnt=1,
                               update_datetime=iso(w.now - 20)))
            w.publish(w.now - 5)
            await explain('other')
            await explain('goal-other', '任务')
            mixed_scopes(issued)
            publish(False)
            await explain('stalled')
            await explain('goal-stalled', '任务')
            publish()
            await explain('progress')
            await explain('goal-progress', '任务')
            target = execute(w, page_name='任务')['missions'][0]
            assert target['progress']['state'] == 'progressed'
            w.now += 300
            for song in range(4, 13):
                w.rows.append(dict(w.rows[-1], song_no=song, update_datetime=iso(w.now - 20)))
            w.publish(w.now - 5)
            await explain('exploration')
            with w.engine.ledger.snapshot() as tx:
                assert tx.execute("SELECT occurred_at,chart FROM growth_memory WHERE player=? AND kind='explore10'",
                                  (player,)).fetchall() == [(w.now - 20, '')]
                assert progress_index.audit(tx, player, w.engine.rules, deep=True)

    try:
        asyncio.run(run())
    finally:
        pool.close()
