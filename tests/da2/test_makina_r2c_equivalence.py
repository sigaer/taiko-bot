"""Repeat late contradictions on a disposable PostgreSQL ledger and real SLIM Publications."""
from contextlib import contextmanager

import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_recovery import interrupt

pytestmark = pytest.mark.usefixtures("score_contracts", "empty_score_database")


@pytest.fixture
def cases(world, monkeypatch):
    from test_r2c_equivalence import EqualEvidence
    from test_r2c_target_scale import start
    from taiko_bot.makina.native import NativeGrant

    def setup(c, source, rows):
        c.w = world(source, self_selected=True)
        start(c, rows, score=820000)
        return c.w

    @contextmanager
    def unavailable(w):
        with monkeypatch.context() as hidden:
            interrupt(hidden, w.fx.publication['previousCommitId'])
            # The same unavailable page can also be reached by the
            # per-chart reader. Subsequent complete pairs remain available.
            first_readable = w.fx.publication['sequence']
            original = NativeGrant.evidence_series

            def available(grant, anchor_seq, anchor_publication, charts):
                if anchor_seq >= first_readable:
                    return original(grant, anchor_seq, anchor_publication, charts)
                return None

            hidden.setattr(NativeGrant, 'evidence_series', available)
            yield

    case = EqualEvidence()
    case.setup, case.interrupt = setup, unavailable
    yield case
    case.doCleanups()


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
@pytest.mark.parametrize('gained', [True, False])
def test_restored_gold(cases, source, gained):
    cases.reset_then_improve(source, gained, True)


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_paid_grade_coverage(cases, source):
    cases.grant_case(source, True)


def test_adjacent_pair_after_outage(cases):
    cases.hiroba_pair(True, True)


def test_only_four_points_left_in_the_week(cases):
    cases.test_a_capped_payment_of_four_can_also_cover_an_ordinary_pass()


def test_corrected_pb_and_badge(cases):
    cases.test_a_recovered_higher_best_and_badge_retire_both_earlier_endpoint_claims()


@pytest.mark.parametrize('exact', [False, True])
def test_perfect_after_dropped_score(cases, exact):
    cases.perfect_case(True, exact)


def test_one_verified_upgrade_after_a_lower_score(cases):
    cases.precise_case(True)


@pytest.mark.parametrize('mode', ['split', 'repeat', 'metadata', 'standing'])
def test_crown_edges_after_an_unchanged_publication(cases, mode):
    cases.crown_edges(mode, True)


@pytest.mark.parametrize('mode', ['earlier', 'fc_first', 'pb_first', 'gold_last'])
def test_repaired_weekly_album(cases, mode):
    cases.split_card(mode, 'restored')


def test_three_real_pbs_without_a_recommendation(cases):
    cases.test_smaller_self_chosen_pbs_still_count_toward_a_song_card()
