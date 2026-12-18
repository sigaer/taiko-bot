"""Read the published world ranking without mutating shared catalog rows."""
from taiko_bot.public_catalog_cache import load_public_json
from taiko_bot.runtime.paths import root


def find_player(taiko_no: str):
    data = load_public_json(root() / "songs/twso_data.json")
    if not isinstance(data, list) or not data:
        raise ValueError("Missing TWSO ranking")
    cn_rank = 0
    for row in data:
        player = str(row["taiko_no"])
        if len(player) < 10:
            cn_rank += 1
        if player == taiko_no:
            return {**row, "cn_rank": cn_rank} if len(player) < 10 else dict(row)
    return None
