"""SLIM, growth RLS and archived chapter corrections in a disposable database."""
import pytest
from test_growth_postgres import db, world, _reject_legacy  # noqa: F401
from test_makina_r2c_equivalence import cases  # noqa: F401

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


def test_bad_interval_counters_do_not_hide_trusted_practice(cases):
    from test_r2c_windows import unusable_counter
    unusable_counter(cases.opened('hiroba'))


def test_a_real_pb_with_the_same_play_clock_and_a_new_baseline(cases):
    from test_r2c_chapter_review import same_clock
    same_clock(cases)


@pytest.mark.parametrize('confirm', [False, True])
def test_late_corrections_before_weekly_preview_and_confirmation(cases, confirm):
    from test_r2c_chapter_review import weekly_share
    weekly_share(cases, confirm=confirm)


def test_monthly_comparison_and_opening_use_current_evidence(cases):
    from test_r2c_chapter_review import monthly_comparison
    monthly_comparison(cases)


@pytest.mark.parametrize('kind', ['week', 'month'])
def test_simultaneous_and_following_batches_cannot_renumber_old_actions(cases, kind):
    from test_r2c_chapter_review import stable_batch
    stable_batch(cases, kind)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_backfill_without_a_reward_week_honors_the_period_boundary(cases, source):
    from test_r2c_chapter_review import without_week
    without_week(cases, source)


def test_second_platform_archive_and_original_proof(cases):
    from test_r2c_chapter_review import across_platforms
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding

    def bind(w, actor):
        mutate_bot_binding(actor, 'upsert', value=w.fx.player, source=w.fx.source, connection_factory=_reject_legacy)

    across_platforms(cases, bind)


def test_weekly_total_includes_all_delayed_records(cases):
    from test_r2c_chapter_review import many_notes
    many_notes(cases, cases.opened('wahlap', rows=6))


def test_period_rechecks_seek_each_publication_once(world, db, monkeypatch):  # noqa: F811
    """A much smaller first batch still supplies the planner's cardinality estimates."""
    from test_growth_postgres import execute
    from test_makina_r2_cost import _analyze, _read_cost, _touched
    from taiko_bot.makina import chapter_evidence
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    conn, run = db
    w = world(self_selected=True)
    w.now = ANCHOR + 600
    w.publish(w.now - 10)
    assert execute(w)['settled'] == 0
    player = w.fx.player

    def pad(first, end, count):
        # No business evidence in these rows. They must all be rejected.
        with conn, conn.cursor() as cur:
            cur.execute("""INSERT INTO growth.practice_event(run_id,id,player,chart,kind,event_key,publication,
                           grade,occurred_at,spec,detail,observed_at)
                           SELECT %s,-n,%s,'song:'||mod(n,%s)||':course:4','play','test/'||n,'old/'||n,
                           'A',%s,'{}',json_build_object('payload',repeat('a',620))::text,%s
                           FROM generate_series(%s,%s) AS n""", (run, player, count, ANCHOR, ANCHOR, first, end))

    pad(1, 66, 1)
    _analyze(conn)
    pad(67, 1481, 14)
    pairs = [(f'song:{n % 14}:course:4', f'old/{n}') for n in range(1454, 1482)]
    seen = []
    verify = chapter_evidence.verify

    def record(row, **options):
        seen.append(row['id'])
        return verify(row, **options)

    monkeypatch.setattr(chapter_evidence, 'verify', record)
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
        with _read_cost(monkeypatch) as plans:
            assert chapter_evidence.period_experiences(tx, grant, w.now, pairs, ANCHOR, ANCHOR + WEEK) == []
    assert sorted(seen) == list(range(-1481, -1453))
    touched = [s for p in plans for s in _touched(p['Plan']) if s[2] == 'practice_event']
    print('R2C_PERIOD_PROBES', touched, flush=True)
    # Allow even one linear scan with stale statistics, plus the actual
    # matches and revisions. Do not scan an old chart for every pair.
    assert touched and sum(s[0] for s in touched) <= 1481 + 3 * len(pairs), touched
