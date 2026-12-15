"""Regression coverage for a missing wiki response during a successful daily refresh."""
from da2.catalog_daily import SONGS, with_wiki_cache


def test_offline_uses_pg_and_does_not_mark_cache_as_live():
    prior = {SONGS: [{"arcade_availability": {"overseas": {"observed_at": "2026-01-02T03:04:00Z"}}}],
             "taiko_song_database.json": [{"songNo": 1384}]}
    supplied = {"wahlap": {"rows": []}}
    resolved = with_wiki_cache(prior, supplied)
    assert resolved["cached_wiki"] == [{"songNo": 1384}]
    assert resolved["wiki_observed_at"] == "2026-01-02T03:04:00Z"
    assert "wiki" not in resolved and "cached_wiki" not in supplied
    live = dict(supplied, wiki=[{"songNo": 1544}])
    assert with_wiki_cache(prior, live) == live
    prior[SONGS][0]["arcade_availability"]["overseas"] = {"cache_mtime": resolved["wiki_observed_at"]}
    assert with_wiki_cache(prior, supplied)["wiki_observed_at"] == resolved["wiki_observed_at"]


def test_incomplete_catalog_is_not_substituted_for_a_valid_snapshot():
    for invalid in ({}, [], [None], ["untrusted"]):
        prior = {SONGS: [], "taiko_song_database.json": invalid}
        assert "cached_wiki" not in with_wiki_cache(prior, {})
