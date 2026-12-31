"""Render the Viewer experimental V2 top 20 under the account score lease."""
from taiko_application.presentation import local
import json

_FIELDS = (
    "song_no", "level", "high_score", "good_cnt", "ok_cnt", "ng_cnt", "rating",
    "option_flg", "best_score_rank", "clear_cnt", "full_combo_cnt",
    "dondaful_combo_cnt", "_hiroba_crown",
)


def render_random_b20(source, params):
    from taiko_bot.offline.viewer import _current
    from taiko_bot.runtime.player.center.b30_support.b30_render import render_b30_image
    from taiko_bot.runtime.player.center.b30_support.taikob_v2 import (
        V2_DIM_COLUMNS, V2_TREND_COLORS, V2_TREND_SHORT_LABELS,
    )

    stamp, current, previous, count, *cards = params
    n = int(count)
    if not 1 <= n <= 20 or not 0 <= len(cards) - n <= 20:
        raise ValueError("invalid top 20")
    entries = [dict(zip(_FIELDS, json.loads(card), strict=True)) for card in cards[:n]]
    scores = {(int(e["song_no"]), int(e["level"])): e["rating"] for e in entries}
    profile = _current(source).get("profile") or {}
    costume = dict(profile.get("gameCostume") or {})
    costume["mydon_name"] = profile.get("mydon_name") or costume.get("mydon_name") or ""
    overall, dims = json.loads(current)
    baseline, prior_dims = json.loads(previous)

    def rating(entry):
        return scores[(entry["song_no"], entry["level"])]

    return render_b30_image(
        0, N=20, min_level=3, rating_label=local("实验 V2 B20", "試験版 V2 B20"),
        userdata={"profile": {"gameCostume": costume}, "songs": entries},
        results_from_userdata_fn=lambda _: entries,
        aggregate_topn_value_fn=lambda *_: overall,
        compute_dim_topn_means_fn=lambda *_: dict(zip(V2_DIM_COLUMNS, dims, strict=True)),
        entry_rating_getter=rating, card_rating_resolver=rating,
        trend_dim_columns=V2_DIM_COLUMNS, trend_short_labels=V2_TREND_SHORT_LABELS,
        trend_colors=V2_TREND_COLORS, observed_at=stamp,
        comparison={"previous": {"rating": baseline,
                                 "dimensions": dict(zip(V2_DIM_COLUMNS, prior_dims, strict=True)),
                                 "top": [json.loads(card) for card in cards[n:]]}},
    )
