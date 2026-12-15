"""Render Viewer account images with the same engines as the Bot."""
import re


def _flag(value):
    return {"0": False, "1": True}[value]


def _count(value, maximum):
    if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= maximum:
        raise ValueError("invalid chart range")
    return int(value)


def render_chart(args):
    source, kind, *params = args
    if not re.fullmatch(r"[1-9][0-9]{0,24}", source):
        raise ValueError("invalid account")
    user = int(source)
    from taiko_bot.offline import viewer

    if kind == "trend":
        size, days, dim, bar, show_all = params
        if dim not in ("", "综合Rating", "大歌力", "体力", "高速处理", "精度力", "节奏处理", "复合处理"):
            raise ValueError("invalid trend dimension")
        image = viewer.generate_rating_trend_image(
            user, N=_count(size, 50), max_days=_count(days, 365),
            selected_dim=dim or None, bar_mode=_flag(bar), show_all=_flag(show_all))
    elif kind == "best":
        size, dim, dynamic = params
        if dim not in ("", "big_song", "rhythm", "complex_proc", "accuracy_power", "stamina", "speed"):
            raise ValueError("invalid best dimension")
        n, origin = _count(size, 50), _flag(dynamic)
        if not dim and not origin:
            image = viewer.render_b30_image(user, N=n)
        else:
            scores = viewer.compute_all_from_userdata(user)
            if not scores:
                raise ValueError("no scores")
            opts = dict(N=n, user_id=user, font_path="assets/fonts/DDFont.ttf")
            if dim:
                image = viewer.generate_dim_top_image(scores, dim=dim, **opts)
            else:
                image = viewer.generate_top_N_image(scores, dynamic_origin=origin, **opts)
    elif kind == "recommend":
        size, key, label = params
        if key not in ("rating", "daigouryoku", "stamina", "speed", "accuracy_power", "rhythm", "complex"):
            raise ValueError("invalid recommendation dimension")
        n = _count(size, 50)
        recs = viewer.compute_recommendations_for_user(user, best_key=key, limit=n)
        image = viewer.generate_recommend_image(
            recs, title="以下是可供参考的推荐歌曲", subtitle=f"维度：{label}  数量：{n}",
            user_id=user, font_path="assets/fonts/DDFont.ttf")
    elif kind == "cloud" and not params:
        image = viewer.render_tcloud_image(user)
    else:
        raise ValueError("invalid account chart")
    return image.getvalue() if hasattr(image, "getvalue") else image
