"""The existing developer endpoint's V1 rating and ordinary recommendation projections."""
import re


def analyze(args):
    from taiko_bot.offline.viewer import _current
    source, kind = args
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", source):
        raise ValueError("invalid source")
    return analyze_songs(_current(source).get("songs"), kind)


def analyze_songs(songs, kind):
    from taiko_bot.offline import score_calculator as sc
    from taiko_application.query import RecommendationContext
    from taiko_application.query.recommendation import project_ordinary_recommendations, project_player_rating

    if not isinstance(songs, list) or len(songs) > 20000:
        raise ValueError("invalid scores")
    if kind == "recommendations":
        config = sc.load_rating_config("./songs/rating_structured_with_ids.json")
        default_ids, _ = sc.identity_inputs()
        stats, catalog, table = sc.domain_candidates.build_all_stats_from_records(
            songs, config, collapse_duplicate_versions=True, default_ids=default_ids)
        rows = sc.recommend_songs(stats, catalog, table, best_key="rating", limit=20)
        return project_ordinary_recommendations(RecommendationContext(rows=rows, basis="rating"))
    if kind != "rating":
        raise ValueError("invalid developer computation")
    ratings = sc.compute_all_from_userdata_records(songs, collapse_duplicate_versions=False)
    result = project_player_rating(RecommendationContext(rating_results=ratings))
    fields = ("big_song", "stamina", "speed", "accuracy_power", "rhythm", "complex_proc")

    def value(row, field):
        return float(getattr(row, field, 0) or 0)

    ranked = sorted(ratings, key=lambda row: value(row, "AI_rating"), reverse=True)[:30]
    result["topSongs"] = [
        {
            "songId": int(row.song_id), "level": int(row.level),
            "title": str(getattr(row, "song_name", "") or ""),
            "rating": round(value(row, "AI_rating"), 6),
            "dimensions": {key.removesuffix("_proc"): round(value(row, key), 6) for key in fields},
        } for row in ranked if int(row.song_id or 0) > 0 and int(row.level or 0) > 0
    ]
    result["topSongsCount"] = len(result["topSongs"])
    return result
