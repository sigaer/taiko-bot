"""RLS and source-owned PostgreSQL Publications. Private disposable test database only."""
from collections import Counter
from contextlib import contextmanager
import json
import os
from statistics import median
from time import perf_counter

import pytest
from makina_r2_benchmark import _Pool
from makina_r2c_scale import meter

from test_growth_postgres import db, world  # noqa: F401

pytestmark = pytest.mark.usefixtures('score_contracts', 'empty_score_database')


@pytest.mark.parametrize('source', ('wahlap', 'hiroba'))
def test_delayed_registration_across_a_long_complete_source_chain(world, source):  # noqa: F811
    from test_r2c_practice import Practice
    from test_r2c_target_scale import long_chain

    c = Practice()
    c.w = world(source, self_selected=True)
    long_chain(c, 'interrupted')
    assert not c.w.path.exists()


def test_full_shortlist_checks_actual_recent_practice(world):  # noqa: F811
    from test_r2c_practice import Practice
    from test_r2c_stalled_selection import stalled_after_pb
    from test_r2c_target_scale import start

    c = Practice()
    c.w = world(self_selected=True)
    start(c, 9, score=899000)
    stalled_after_pb(c)
    assert not c.w.path.exists()


@contextmanager
def cost(patch, sql, batches, stage):
    """Observe real lab calls. The hooks never supply a result or bypass a read."""
    from da2.growth import BusinessTransaction
    from taiko_bot.makina import continuous_settlement, display_receipts, practice_changes
    from taiko_bot.runtime.request_timing import RequestTrace
    from taiko_store import practice_evidence

    trace = RequestTrace(platform='onebot_v11', profile='center')
    counts = Counter()
    original = BusinessTransaction.execute

    def execute(tx, query, *args, **kwargs):
        result = original(tx, query, *args, **kwargs)
        counts['execute'] += 1
        if 'UPDATE practice_observation' in query:
            counts['update'] += 1
            counts['rows'] += result.rowcount
        if query.startswith('SELECT observation FROM practice_observation'):
            counts['read_one'] += 1
        return result

    def wrap(module, name, key, weight=lambda *a, **k: 1):
        f = getattr(module, name)

        def recorded(*a, **k):
            counts[key] += weight(*a, **k)
            return f(*a, **k)
        hook.setattr(module, name, recorded)

    def goal_samples(conn, grant, now, budget, chart, goals, started, previous, samples, *a, **k):
        if not goals:
            counts['independent'] += len(samples)
            return 0
        return len(samples)

    with patch.context() as hook, trace.activate():
        hook.setattr(BusinessTransaction, 'execute', execute)
        wrap(display_receipts, '_read', 'display')
        wrap(practice_changes, '_walk', 'walk')
        wrap(continuous_settlement, '_consume', 'goal_samples', goal_samples)
        # The delayed-delivery path can also call attendance directly.
        wrap(continuous_settlement, 'attendance', 'goal_checks')
        wrap(practice_evidence, 'enroll', 'enrolled', lambda store, charts, sequence: len(charts))
        before = sql.copy()
        start = perf_counter()
        yield counts
        counts['ms'] = round((perf_counter() - start) * 1000, 1)
        counts['queries'] = sql['queries'] - before['queries']
        counts['objects'] = trace.counts.get('score_objects', 0)
    print('R2C_TARGET', batches, stage, dict(counts), flush=True)


def cards_for_batch(w, offset):
    """Nine distinct real recommendation slots, with different charts in each batch."""
    from test_native import action

    cards = w.pool()
    assert len(cards) == 9
    for song, card in enumerate(cards, offset * 9 + 1):
        template = action(song)
        card.update({k: template[k] for k in ('actionId', 'family', 'chart_id', 'title')})
    return cards


def still_available(c, total):
    from taiko_bot.makina import goal_suggestions
    from taiko_bot.makina.display_catalog import load_catalog

    # Updating only a self-selected song must not make old goals stale for
    # an explicit selection, despite their being absent from the change set.
    charts = ('song:1:course:4', f'song:{total - 8}:course:4')
    rows = c.sql("SELECT id,spec FROM practice_target WHERE json_extract(spec,'$.chart') IN (?,?)", *charts)
    ids = [i for i, raw in rows if json.loads(raw)['category'] == 'score_growth']
    assert len(ids) == 2
    w = c.w
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as conn:
        catalog = load_catalog(grant._songs, grant.catalog_revision, grant.source)
        held = goal_suggestions.by_id(conn, grant, w.now, ids, catalog)
        assert {item.chart: item.aim for item in held.values()} == dict.fromkeys(charts, 410)
        home = goal_suggestions.select(conn, grant, w.now, None, single=True, catalog=catalog)
        assert len(home) == 1 and home[0].daily


def many_targets(c, batches, mode, measure):
    from test_r2c_progress_audit import ProgressAudit
    from test_r2c_target_scale import start, issue
    from taiko_bot.makina.release_calendar import WEEK
    from taiko_bot.makina.service import sync_sheet_delivery

    w, total = c.w, batches * 9
    start(c, total + 1)

    def home():
        assert '真希奈' in c.ask('makina')

    def no_pending():
        for table in ('practice_pending_goal', 'practice_evidence_gap'):
            assert c.scalar(f'SELECT COUNT(*) FROM {table}') == 0

    home()
    repeats = int(os.getenv('R2C_TARGET_REPEAT', '1'))
    assert 1 <= repeats <= 20
    plays = weeks = 0
    for batch in range(1, batches + 1):
        w.now += WEEK
        w.publish(w.now - 60)
        issue(w, cards_for_batch(w, batch - 1), registered=False)
        if mode == 'weekly':
            with measure(batch, 'ack') as ack:
                sync_sheet_delivery(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)
            # Authorization needs every active target. Enrollment needs only the new charts.
            assert ack['display'] == 9 * batch
            assert ack['enrolled'] == 9
        elif batch < batches:
            continue
        with measure(batch, 'home') as cost:
            home()
        assert cost['walk'] <= 1
        assert cost['objects'] <= 2 * batch + 2
        assert cost['display'] <= 2 * batch * 9 + 1
        assert cost['goal_samples'] == cost['goal_checks'] == 0
        if batch not in (1, 3, 6, 10, 20, 30, batches):
            continue
        assert c.scalar("SELECT COUNT(*) FROM practice_target WHERE status='offered'") == 18 * batch
        no_pending()
        weeks += 1
        warm_ms, new_ms = [], []
        for _ in range(repeats if batch == batches else 1):
            with measure(batch, 'warm') as warm:
                home()
            assert warm['update'] == warm['walk'] == 0
            c.sync(total + 1, seconds=120)
            with measure(batch, 'one') as one:
                home()
            # Count SQL statements separately from rows updated by one bulk statement.
            assert one['read_one'] == 0
            assert one['update'] <= (9 * batch + 199) // 200
            assert one['goal_samples'] == one['goal_checks'] == 0 and one['independent'] == 1
            plays += 1
            assert c.count('TRUE') == c.count("kind='play'") == plays
            assert c.scalar('SELECT COUNT(*) FROM weekly_reward_opportunity') == weeks
            warm_ms.append(warm['ms'])
            new_ms.append(one['ms'])
        if len(new_ms) > 1:
            print('R2C_TARGET_P50', batch, mode, repeats, median(warm_ms), median(new_ms), flush=True)
    still_available(c, total)
    c.sync(seconds=120)
    with measure(batches, 'unchanged') as unchanged:
        home()
    assert unchanged['goal_samples'] == unchanged['goal_checks'] == unchanged['independent'] == 0
    assert c.count('TRUE') == plays
    still_available(c, total)
    c.sync(1, total - 1, seconds=120, high_score=950000, full_combo_cnt=1)
    with measure(batches, 'two') as two:
        home()
    assert two['goal_samples'] == two['goal_checks'] == 2
    no_pending()
    assert c.count("kind='play'") == plays + 2
    assert dict(c.sql("SELECT chart,COUNT(*) FROM practice_event WHERE kind='goal' GROUP BY chart")) == {
        'song:1:course:4': 2, f'song:{total - 1}:course:4': 2}
    assert c.sql("SELECT kind,COUNT(*) FROM practice_event WHERE kind LIKE ? GROUP BY kind ORDER BY kind", 'growth-%') == [
        ('growth-crown', 2), ('growth-pb', 2)]
    assert c.scalar('SELECT COUNT(*) FROM weekly_reward_opportunity') == weeks + 2
    paid = c.sql('SELECT * FROM reward ORDER BY id')
    home()
    assert c.sql('SELECT * FROM reward ORDER BY id') == paid
    ProgressAudit.assert_history(c)
    assert not w.path.exists()


@pytest.mark.parametrize('mode', ('weekly', 'backlog'))
def test_many_active_batches_then_one_unrelated_play(world, monkeypatch, mode):  # noqa: F811
    from test_r2c_practice import Practice

    batches = int(os.getenv('R2C_TARGET_BATCHES', '4'))
    assert 3 <= batches <= 52
    c = Practice()
    c.w = world(catalog_size=9 * batches + 1, self_selected=True)
    pool, sql = _Pool(monkeypatch), Counter()
    try:
        with meter(monkeypatch, sql), pool.active():
            many_targets(c, batches, mode, lambda n, stage: cost(monkeypatch, sql, n, stage))
    finally:
        pool.close()


@pytest.mark.parametrize('source', ('wahlap', 'hiroba'))
def test_undated_goal_and_later_provable_gold(world, source):  # noqa: F811
    from test_r2c_practice import Practice
    from test_r2c_target_scale import first_standing

    c = Practice()
    c.w = world(source, self_selected=True)
    first_standing(c, 'interrupted', long=True)
    assert not c.w.path.exists()


def test_after_gold_an_unprocessed_play_is_independent(world):  # noqa: F811
    from test_r2c_practice import Practice
    from test_r2c_target_scale import after_gold

    c = Practice()
    c.w = world(self_selected=True)
    after_gold(c, 'registered')
    assert not c.w.path.exists()
