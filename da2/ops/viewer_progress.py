"""Public Viewer progress choices derived with the exact rendering queries."""
from taiko_bot import progress_data
from taiko_bot.regional_progress import ProgressQueries


def progress_options():
    from sakura_taiko_core.chart import progress_catalog as query
    from taiko_bot.runtime.player.center.progress_support.progress_catalog import SONG_DATA_PATH
    from taiko_bot.runtime.player.center.progress_support.render import DEFAULT_PROGRESS_PAGE_SIZE

    source = ProgressQueries(lambda: SONG_DATA_PATH)
    catalog = source.inputs(rating=True, static=True)
    available = source.load_star_progress_chart_keys()
    named = progress_data.load(SONG_DATA_PATH.with_name("music_donda_list.json"))

    def pages(count):
        return (count + DEFAULT_PROGRESS_PAGE_SIZE - 1) // DEFAULT_PROGRESS_PAGE_SIZE

    def offered(row):
        if not isinstance(row, dict):
            return False
        name = str(row.get("song_name") or "")
        level = 5 if "（裏）" in name or "(裏)" in name else 4
        try:
            return (int(row["id"]), level) in available
        except (KeyError, TypeError, ValueError):
            return False

    named_pages = {}
    for name, rows in sorted(named.items()):
        if isinstance(rows, list) and (count := sum(offered(row) for row in rows)):
            named_pages[name] = pages(count)

    def ranges(keys, read, convert):
        result = {}
        for key in sorted(keys, key=float):
            count = len(read(convert(key), catalog=catalog))
            if count:
                result[str(key)] = pages(count)
        return result

    passing = ranges(query.available_pass_progress_keys(catalog=catalog), query.query_progress_items_by_pass_const, str)
    comprehensive = ranges(query.available_const_progress_keys(catalog=catalog), query.query_progress_items_by_const, float)
    stars = ranges(query.available_star_progress_values(catalog=catalog), query.query_progress_items_by_star, int)
    return {
        "stars": [int(key) for key in stars], "named": list(named_pages),
        "constants": {"pass": list(passing), "comprehensive": list(comprehensive)},
        "pages": {"pass": passing, "comprehensive": comprehensive, "star": stars, "named": named_pages},
    }
