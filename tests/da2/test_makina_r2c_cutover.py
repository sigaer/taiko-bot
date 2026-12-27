"""The production ledger sees the same retirement and new-delivery boundary."""
import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_equivalence import cases  # noqa: F401

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
@pytest.mark.parametrize('mode', ['batch', 'gold', 'new-target'])
@pytest.mark.parametrize('paid', [False, True])
def test_early_and_current_practice_on_the_same_score(world, source, mode, paid):
    from test_r2c_cutover import replay
    from test_r2c_practice import Practice
    c = Practice()
    c.w = world(source, self_selected=True)
    replay(c, mode, paid=paid)


@pytest.mark.parametrize('whole_year', [False, True])
def test_first_confirmed_sheet_owns_the_calendar(world, whole_year):
    from test_makina_r2c_audit import QQ, bind
    from test_r2c_cutover import recovered_origin
    from test_r2c_practice import Practice
    c = Practice()
    c.w = world('wahlap', self_selected=True)
    bind(c.w, QQ)
    recovered_origin(c, QQ, whole_year=whole_year)


def test_purchase_crossing_the_last_second_of_a_season(world):
    from test_r2c_cutover import exchange_at_boundary
    from test_r2c_practice import Practice
    c = Practice()
    c.w = world('wahlap', self_selected=True)
    exchange_at_boundary(c)


def test_a_retracted_milestone_stays_out_of_shared_archives(cases):
    from test_makina_r2c_audit import QQ, bind
    from test_r2c_cutover import revoked_moment
    revoked_moment(cases, QQ, bind)


def test_recovery_after_old_or_incomplete_progress(world):
    from test_r2c_cutover import recovered_pointer
    from test_r2c_practice import Practice
    c = Practice()
    c.w = world('wahlap', self_selected=True)
    recovered_pointer(c)


def test_calendar_does_not_recheck_other_players_first_sheets(world, db, monkeypatch):
    """Delivery 1 is local to each player, and target IDs interleave across players."""
    from test_growth_postgres import execute
    from test_makina_r2_cost import _analyze, _read_cost, _touched
    from taiko_bot.makina import chapter_evidence, chapters, first_delivery

    w = world()
    execute(w)
    player = w.fx.player
    conn, run = db
    with w.engine.ledger.snapshot() as tx:
        expected = chapter_evidence.first_sheet(tx, player)
        assert expected and expected['at'] == w.now
    with conn, conn.cursor() as cur:
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run,))
        cur.execute("""CREATE TEMP TABLE pad ON COMMIT DROP AS
                       SELECT 'other/'||n AS player,1000+n AS id,1 AS delivery FROM generate_series(1,10000) n
                       UNION ALL SELECT %s,100000+n,n+1 FROM generate_series(1,30000) n""", (player,))
        cur.execute("""INSERT INTO growth.player(player,created_at,first_publication,last_publication)
                       SELECT player,%s,'qa','qa' FROM pad WHERE delivery=1""", (w.now,))
        cur.execute("""INSERT INTO growth.practice_target(id,player,goal_key,spec,status,created_at,started_at)
                       SELECT id,player,'qa/'||id,'{}','completed',%s,%s FROM pad""", (w.now, w.now))
        cur.execute("""INSERT INTO growth.practice_target_exposure(target,delivery,action,at)
                       SELECT id,delivery,'a0',%s FROM pad""", (w.now,))
        cur.execute("""INSERT INTO growth.practice_delivery_sync(player,delivery,digest,reason,at)
                       SELECT player,delivery,repeat('a',64),'synchronized',%s FROM pad""", (w.now,))
    _analyze(conn)
    with w.engine.ledger.snapshot() as tx:
        assert first_delivery.read(tx, player) == first_delivery.reference(tx, player)
        with _read_cost(monkeypatch) as plans:
            assert chapters.origin(tx, player, w.now).kind == 'delivery'
            assert chapter_evidence.first_sheet(tx, player) == expected
    reads = [row for plan in plans for row in _touched(plan['Plan'])]
    assert reads and max(row[0] for row in reads) < 500, sorted(reads, reverse=True)[:5]
