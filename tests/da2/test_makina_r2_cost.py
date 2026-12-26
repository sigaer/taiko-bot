"""Bound hot-home work with run-level PostgreSQL policies, using only a lab run."""
import asyncio
from contextlib import contextmanager
import os

import pytest
from test_growth_postgres import db, world  # noqa: F401 - isolated runtime fixtures

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]

# What a later settlement needs to replay an old attendance fact.
SPEC = '{"behavior_category":"replay","category":"replay","chart":"song:2:course:4"}'


def _analyze(conn, *, visits=True):
    # The small database may also contain prior test runs. Give each
    # measurement the same planner statistics as its padded counterpart.
    with conn, conn.cursor() as cur:
        cur.execute("""ANALYZE growth.practice_event,growth.practice_target,growth.practice_observation,
                       growth.practice_delivery_sync,growth.practice_target_exposure,growth.reward,growth.display_receipt""")
        if visits:
            cur.execute('ANALYZE growth.makina_visit,growth.makina_visit_event')


def _pad(conn, run, n, old_week, *, visits=True, player='10001'):
    """Old keys in the test run only. Newest confirmed practice stays untouched."""
    with conn, conn.cursor() as cur:
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run,))
        cur.execute("SET LOCAL search_path=pg_catalog,growth")
        cur.execute("CREATE TEMP TABLE actor ON COMMIT DROP AS SELECT player FROM growth.player "
                    "WHERE run_id=%s AND player=%s", (run, player))
        assert cur.rowcount == 1
        cur.execute("CREATE TEMP TABLE numbers ON COMMIT DROP AS SELECT generate_series(1,%s) AS n", (n,))
        cur.execute("""INSERT INTO cycle SELECT player,%s,%s,%s,frozen_publication,rules,starting_crowns,
                       original_cap,%s FROM cycle WHERE run_id=%s AND player=%s ORDER BY week DESC LIMIT 1""",
                    (old_week, old_week + 604800, old_week + 604800, old_week + 604800, run, player))
        cur.execute("""INSERT INTO reward(id,player,week,kind,entitlement,at,reason,reference,rule_version,
                       normalization_version) SELECT -n,player,%s,'padding','old/'||n,%s,'padding','{}','qa','qa'
                       FROM actor,numbers""", (old_week, old_week))
        cur.execute("""INSERT INTO practice_event(id,player,chart,kind,event_key,publication,grade,occurred_at,
                       reward_week,spec,detail,observed_at) SELECT -n,player,'song:2:course:4','play','qa/'||n,
                       'old/'||n,'A',%s,%s,%s,'{}',%s FROM actor,numbers""", (old_week, old_week, SPEC, old_week))
        cur.execute("""INSERT INTO practice_target(id,player,goal_key,spec,status,created_at)
                       SELECT -n,player,'qa/'||n,'{}','invalid',%s FROM actor,numbers""", (old_week,))
        if visits:
            cur.execute("""INSERT INTO makina_visit(id,player,request_key,delivered_at,page,copy_id)
                           SELECT -n,player,'old/'||n,%s,'主页','archive' FROM actor,numbers""", (old_week,))
            # The first fresh run has tiny stale statistics until ANALYZE.
            # Make foreign-key validation use the indexed visit key during setup too.
            cur.execute("ANALYZE growth.makina_visit")
            cur.execute("""INSERT INTO makina_visit_event(player,event_key,request_key)
                           SELECT player,'anchor/'||(-n),'old/'||n FROM actor,numbers""")
        cur.execute("""INSERT INTO practice_delivery_sync(player,delivery,digest,reason,at)
                       SELECT player,-n,repeat('a',64),'qa',%s FROM actor,numbers""", (old_week,))
        cur.execute("ANALYZE growth.practice_target")
        cur.execute("""INSERT INTO practice_target_exposure(target,delivery,action,at)
                       SELECT -n,-n,'qa',%s FROM numbers""", (old_week,))
        cur.execute("""INSERT INTO practice_observation(player,chart,started_at,baseline,observation)
                       SELECT player,'old/'||n,%s,'{}','{}' FROM actor,numbers""", (old_week,))
        cur.execute("""INSERT INTO display_receipt(player,batch,action,payload,checksum)
                       SELECT player,'old/'||n,'qa','{}',repeat('a',64) FROM actor,numbers""")
    _analyze(conn, visits=visits)


def _touched(node):
    if node.get('Relation Name') or node.get('Index Name'):
        rows = node['Actual Rows'] + node.get('Rows Removed by Filter', 0)
        yield (node['Actual Loops'] * rows, rows, node.get('Relation Name', ''), node['Node Type'],
               node.get('Index Name', ''))
    for child in node.get('Plans', ()):
        yield from _touched(child)


@pytest.mark.usefixtures('empty_score_database')
def test_early_bulk_visits_seek_only_the_actual_revisions(world, db, monkeypatch):  # noqa: F811
    """The first few batches may arrive before planner statistics catch up."""
    from test_growth_postgres import execute
    from taiko_bot.makina import practice_revision, shared_experience_query, weekly_tiers
    from taiko_bot.makina.release_calendar import ANCHOR

    conn, run = db
    w = world(self_selected=True)
    w.now = ANCHOR + 600
    w.publish(w.now - 10)
    assert execute(w)['settled'] == 0
    player = w.fx.player
    with conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO growth.practice_event(run_id,id,player,chart,kind,event_key,publication,
                       grade,occurred_at,spec,detail,observed_at)
                       SELECT %s,n,%s,'song:' || mod(n,100) || ':course:4','growth-pb',
                       CASE WHEN n=1200 THEN 'revision/1000' ELSE lpad(n::text,64,'0') END,
                       'old/'||(CASE WHEN n=1199 THEN 1099 ELSE n END),'A',%s,%s,
                       json_build_object('payload',repeat('a',620))::text,%s
                       FROM generate_series(1,1200) AS n""",
                    (run, player, ANCHOR, SPEC, ANCHOR))
        cur.execute("""INSERT INTO growth.weekly_reward_opportunity
                       (run_id,player,week,chart,event_id,slot,growth,reason,recorded_at)
                       SELECT run_id,player,%s,chart,id,id-999,1,'qa',%s FROM growth.practice_event
                       WHERE run_id=%s AND player=%s AND id BETWEEN 1000 AND 1011""",
                    (ANCHOR, ANCHOR, run, player))
        assert cur.rowcount == 12
    with w.engine.ledger.snapshot() as tx, _read_cost(monkeypatch) as plans:
        q = 'SELECT id FROM practice_event e WHERE player=? AND e.id>=? AND ' + practice_revision.current()
        assert {row[0] for row in tx.execute(q, (player, 900))} == set(range(900, 1201)) - {1000}
    examined = [s for plan in plans for s in _touched(plan['Plan']) if s[2] == 'practice_event']
    print('R2C_BULK_REVISION_PROBES', examined, flush=True)
    # Even a scan of the entire fresh table once is cheap. Re-reading it
    # for each of the 301 candidates examined 361,200 rows.
    assert examined and sum(s[0] for s in examined) < 4 * 1200, examined
    with w.engine.ledger.snapshot() as tx, _read_cost(monkeypatch) as plans:
        page = shared_experience_query._anchors(tx, player, 48, 1101, False)
        # The same publication also appears above the cursor, as id 1199.
        assert [row[2] for row in page] == [1100, *range(1098, 1051, -1)]
    examined = [s for plan in plans for s in _touched(plan['Plan']) if s[2] == 'practice_event']
    print('R2C_BULK_OVERLAP_PROBES', examined, flush=True)
    assert examined and sum(s[0] for s in examined) < 4 * 1200, examined
    with w.engine.ledger.snapshot() as tx, _read_cost(monkeypatch) as plans:
        slots, revised = weekly_tiers.slots(tx, player, ANCHOR)
        assert revised and len(slots) == 12
        assert [(n, rev) for _, n, rev in slots if rev is not None] == [(1000, 1200)]
    examined = [s for plan in plans for s in _touched(plan['Plan']) if s[2] == 'practice_event']
    print('R2C_BULK_SLOT_PROBES', examined, flush=True)
    assert examined and sum(s[0] for s in examined) < 4 * 1200, examined


def test_corrections_outside_a_bulk_window_still_apply(world):
    from test_growth_postgres import execute
    from test_r2c_windows import check_corrections
    from taiko_bot.makina.release_calendar import ANCHOR

    w = world(self_selected=True)
    w.now = ANCHOR + 600
    w.publish(w.now - 10)
    assert execute(w)['settled'] == 0
    check_corrections(w)


def test_corrections_probe_one_key_even_on_the_same_chart(world, db, monkeypatch):  # noqa: F811
    """Both ends of a page must work, even with 30k other PBs on that very chart."""
    from test_growth_postgres import execute
    from taiko_bot.makina import practice_revision
    from taiko_bot.makina.release_calendar import ANCHOR

    conn, run = db
    w = world(self_selected=True)
    w.now = ANCHOR + 600
    w.publish(w.now - 10)
    assert execute(w)['settled'] == 0
    player = w.fx.player
    with conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO growth.practice_event(run_id,id,player,chart,kind,event_key,publication,
                       grade,occurred_at,spec,detail,observed_at)
                       SELECT %s,-n,%s,'song:2:course:4','growth-pb',
                       CASE WHEN n=1 THEN 'revision/-29999' ELSE 'qa/'||n END,
                       'old/'||n,'A',%s,%s,'{}',%s FROM generate_series(1,30000) AS n""",
                    (run, player, ANCHOR, SPEC, ANCHOR))
    _analyze(conn)
    with w.engine.ledger.snapshot() as tx, _read_cost(monkeypatch) as plans:
        ids = {-1, -2, -15000, -29999, -30000}
        actual = {row[0] for row in tx.execute('SELECT id FROM practice_event e WHERE player=? AND '
                  'id IN (?,?,?,?,?) AND ' + practice_revision.current(), (player, *ids))}
        assert actual == ids - {-29999}
        bulk = {row[0] for row in tx.execute('SELECT id FROM practice_event e WHERE player=? AND '
                'id IN (?,?,?,?,?) AND ' + practice_revision.for_player(), (player, *ids, player))}
        assert bulk == actual
    examined = [s for p in plans for s in _touched(p['Plan']) if s[2] == 'practice_event']
    print('R2C_REVISION_PROBES', examined, flush=True)
    assert examined and max(s[0] for s in examined) < 500, examined


@contextmanager
def _read_cost(monkeypatch):
    """Replay just the SELECTs on the same app cursor/role. Never emit SQL, bindings or plans."""
    from da2 import growth
    execute, session = growth.BusinessTransaction.execute, growth.session
    plans = []

    def inspect(cur):
        with cur.connection.cursor() as inspector:
            inspector.execute(b'EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + cur.query)
            plans.append(inspector.fetchone()[0][0])
            if os.getenv('R2C_TRACE_COST'):
                import traceback
                from pathlib import Path
                touched = [value for value in _touched(plans[-1]['Plan']) if value[0] >= 500]
                if touched:
                    print('R2C_SCAN', touched[:5], [(Path(f.filename).name, f.name, f.lineno)
                                                   for f in traceback.extract_stack()[-7:-2]], flush=True)

    def trace(tx, query, params=()):
        result = execute(tx, query, params)
        if tx.domain == 'growth' and query.strip().upper().startswith(('SELECT', 'WITH')):
            inspect(tx.cursor)
        return result

    @contextmanager
    def cards(*args, **kwargs):
        with session(*args, **kwargs) as cur:
            yield cur
            if cur.query and cur.query.startswith(b'SELECT r.batch,'):
                inspect(cur)

    with monkeypatch.context() as hook:
        hook.setattr(growth.BusinessTransaction, 'execute', trace)
        hook.setattr(growth, 'session', cards)
        yield plans


def test_indexed_home_with_run_level_security(world, db, monkeypatch):  # noqa: F811
    from experience import iso
    from taiko_bot.makina import goal_rewards
    from taiko_bot.makina.reward_weeks import WEEK, week_start
    from taiko_bot.makina.service import handle_text

    w = world()
    conn, run = db
    week = week_start(w.now)
    monkeypatch.setattr(goal_rewards, 'TABLES', ((week, goal_rewards.TABLES[0][1]),))
    serial = 0

    def send(command='makina'):
        nonlocal serial
        serial += 1
        messages = []

        async def reply(body, verify, **kwargs):
            verify()
            messages.append(body)

        asyncio.run(handle_text(w.fx.actor, command, w.fx.reader, w.engine, reply,
                                request_key=f'qa/{serial}', clock=lambda: w.now))
        assert len(messages) == 1
        return messages[0]

    def play(numbers, score):
        w.now += 120
        for row in w.rows:
            if row['song_no'] in numbers:
                row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1, high_score=score,
                           update_datetime=iso(w.now - 20))
        w.publish(w.now - 5)
        send('makina 结算')

    def inspect(label):
        with _read_cost(monkeypatch) as plans:
            text = send()
            # The standard PG fixture's score goals are all growth level.
            # Its eligible stretch is the FC on chart 8, also a possible third gold.
            assert '合成曲 8' in text and '同时补齐两项周加成' in text
            assert '三档齐鸣 2/3' in text and '金色三重奏 2/3' in text
        scans = [value for plan in plans for value in _touched(plan['Plan'])]
        max_touched, *path = max(scans)
        per_loop = max(scan[1] for scan in scans)
        elapsed = sum(p['Execution Time'] for p in plans)
        blocks = sum(p['Plan']['Shared Hit Blocks'] + p['Plan']['Shared Read Blocks'] for p in plans)
        print(f'{label}  reads={len(plans)}  max_rows={max_touched}  per_loop={per_loop}  '
              f'blocks={blocks}  explain_ms={elapsed:.3f}')
        # The planner can repeatedly scan a one-page table shared with
        # other small QA runs. Bound every probe and, for a long history,
        # also the total over all loops, including discarded rows.
        assert per_loop < 500, sorted(scans, key=lambda scan: scan[1], reverse=True)[:5]
        if label != 'small':
            assert max_touched < 500, path
        return len(plans)

    send()
    for score in range(820100, 820800, 100):
        play({2}, score)
    play({2, 16}, 945000)
    play({10}, 900000)
    for _ in range(8):
        send()
    _analyze(conn)
    before = inspect('small')
    assert before >= 20
    _pad(conn, run, 30000, week - WEEK * 4)
    assert inspect('large') <= before + 2
    for _ in range(6):
        send()
    assert inspect('large-warm') <= before + 2
