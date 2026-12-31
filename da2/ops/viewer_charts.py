"""Render Viewer account images with the same engines as the Bot."""
from taiko_application.presentation import local
import re

from taiko_bot.viewer_presentation import dimension_label


def _flag(value):
    return {"0": False, "1": True}[value]


def _count(value, maximum):
    if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= maximum:
        raise ValueError("invalid chart range")
    return int(value)


def player_id(source):
    # A Taiko number is an opaque score partition, including its leading zeros.
    if not re.fullmatch(r"[0-9]{1,25}", source) or not source.strip("0"):
        raise ValueError("invalid account")
    return source


def _my_don_source(source):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", source):
        raise ValueError("invalid My Don source")
    return source


def my_don_titles(args):
    source, = args
    from taiko_bot.offline.viewer import _current
    from taiko_bot.runtime.player.center.song_title_showcase import (
        list_song_title_showcase_candidates, serialize_showcase_titles,
    )

    songs = _current(_my_don_source(source)).get("songs")
    if not isinstance(songs, list):
        raise ValueError("missing My Don scores")
    return serialize_showcase_titles(list_song_title_showcase_candidates(songs))


def _font_path():
    from taiko_bot.runtime.paths import root
    return str(root() / "assets/fonts/DDFont.ttf")


def _notice(text):
    from taiko_bot.runtime.player.center.progress_support.render import _render_simple_notice
    return _render_simple_notice(text, 1060, 24, _font_path(), 28, (245, 247, 250), (28, 32, 36))


def render_chart(args, *, dress=None):
    source, kind, *params = args
    if kind == "random-b20":
        from .random_b20 import render_random_b20
        return render_random_b20(_my_don_source(source), params)
    if kind == "my-don":
        layout, *titles = params
        if layout not in {"nickname", "full", "full_gold"} or len(titles) > 5:
            raise ValueError("invalid My Don layout or slots")
        from taiko_bot.offline.viewer import render_my_don_image
        return render_my_don_image(_my_don_source(source), title_overrides=titles, showcase_layout=layout, dress=dress)
    user = player_id(source)
    from taiko_bot.offline import viewer

    if kind == "trend":
        size, days, dim, bar, show_all = params
        if dim not in ("", "综合Rating", "大歌力", "体力", "高速处理", "精度力", "节奏处理", "复合处理"):
            raise ValueError("invalid trend dimension")
        image = viewer.generate_rating_trend_image(
            user, N=_count(size, 50), max_days=_count(days, 365),
            selected_dim=dim or None, bar_mode=_flag(bar), show_all=_flag(show_all))
        if image is None:
            return _notice(local("所选时段暂无可计算的历史成绩，请调整日期范围或同步成绩。", "この期間に集計できる成績はありません。期間を変更するか、成績を同期してください。"))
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
                return _notice(local("暂无可计算的成绩，请先同步或录入成绩。", "集計できる成績はありません。先に成績を同期するか入力してください。"))
            opts = dict(N=n, user_id=user, font_path=_font_path())
            if dim:
                image = viewer.generate_dim_top_image(scores, dim=dim, **opts)
            else:
                image = viewer.generate_top_N_image(scores, dynamic_origin=origin, **opts)
    elif kind == "recommend":
        _, image = _recommendations(user, *params, include_image=True)
        if image is None:
            return _notice(local("当前成绩和所选维度下暂无可推荐的谱面。", "現在の成績と選択した指標に合うおすすめ譜面はありません。"))
    elif kind == "cloud" and not params:
        try:
            image = viewer.render_tcloud_image(user)
        except ValueError as error:
            if str(error) != "no_play_data":
                raise
            return _notice(local("暂无游玩次数记录，同步游玩数据后即可生成词云。", "プレイ回数の記録がありません。成績を同期してからワードクラウドを生成してください。"))
    else:
        raise ValueError("invalid account chart")
    return image.getvalue() if hasattr(image, "getvalue") else image


def _recommendations(user, size, key, label, *, include_image):
    from taiko_bot.offline import viewer

    if key not in ("rating", "daigouryoku", "stamina", "speed", "accuracy_power", "rhythm", "complex"):
        raise ValueError("invalid recommendation dimension")
    count = _count(size, 50)
    rows = viewer.compute_recommendations_for_user(user, best_key=key, limit=count)
    image = None
    if include_image and rows:
        image = viewer.generate_recommend_image(
            rows, title=local("以下是可供参考的推荐歌曲", "おすすめ曲"), subtitle=local(f"维度：{label}  数量：{count}", f"指標：{dimension_label(label)}　曲数：{count}"),
            user_id=user, font_path=_font_path())
    return rows, image


def recommendation_tool(args):
    """Export exactly the rows shown in the image, under the same score lease."""
    import base64
    from taiko_bot.offline.recommendation_intelligence import project_ordinary_recommendations

    source, size, key, label, image_flag = args
    rows, image = _recommendations(player_id(source), size, key, label, include_image=_flag(image_flag))
    result = project_ordinary_recommendations(rows, basis="big_song" if key == "daigouryoku" else key)
    if image is not None:
        data = image.getvalue() if hasattr(image, "getvalue") else image
        result["image"] = base64.b64encode(data).decode("ascii")
    return result
