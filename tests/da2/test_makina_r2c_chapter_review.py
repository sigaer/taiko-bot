"""SLIM, growth RLS and archived chapter corrections in a disposable database."""
import pytest
from test_growth_postgres import db, world, _reject_legacy  # noqa: F401
from test_makina_r2c_equivalence import cases  # noqa: F401

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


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
