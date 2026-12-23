"""Use the resolved catalog for translations and reviewed hidden conditions."""
from da2 import catalog
from taiko_bot.public_catalog_cache import catalog_cache, load_public_json


@catalog_cache(maxsize=1)
def reviewed_links(path):
    if not catalog.enabled(path) and not path.is_file():
        return ()
    document = load_public_json(path)
    if document.get("schema_version") != 2:
        return ()
    complete = {row["official_title_id"]: row for row in document["title_bindings"] if row.get("complete")}
    rows = []
    for row in document["relations"]:
        if not (row.get("reviewed_hidden") or row.get("song_match_method") == "reviewed_alias"):
            continue
        if row.get("song_match") != "matched" or len(row.get("song_ids", [])) != 1:
            continue
        for title_id in row.get("title_ids", []):
            binding = complete.get(title_id)
            if (binding and binding["title_name"] == row["title_name"]
                    and row["song_ids"] == binding["song_ids"]):
                rows.append(row)
                break
    return tuple(rows)
