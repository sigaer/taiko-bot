"""Request-local rendering choices for the Viewer. Never used for authorization."""
from contextlib import contextmanager, nullcontext
from taiko_application.presentation import local, presentation_scope

# Dimensions are also keys in archived score data. Only translate rendered labels.
_DIMENSIONS = {
    "综合": "総合", "综合Rating": "総合Rating",
    "高速处理": "高速処理", "节奏处理": "リズム処理", "复合处理": "複合処理",
    "节奏": "リズム", "复合": "複合", "爆发": "瞬発", "手速": "手速",
}


def dimension_label(name):
    return local(name, _DIMENSIONS.get(name, name))


@contextmanager
def viewer_scope(kind, region, locale):
    if region not in ("cn", "jp", "asia", "kr") or locale not in ("zh", "ja"):
        raise ValueError("invalid viewer presentation")
    catalog = nullcontext()
    if kind in ("progress", "progress-options") or (
        region != "cn" and kind in ("chart", "recommendation", "recommendation-tool", "growth")
    ):
        from taiko_bot.regional_progress import catalog_scope
        from taiko_bot.runtime.player.center.progress_support.progress_catalog import SONG_DATA_PATH
        catalog = catalog_scope(SONG_DATA_PATH, region)
    with presentation_scope(locale), catalog as selected:
        yield selected
