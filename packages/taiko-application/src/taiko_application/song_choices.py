"""Bound song search replies after matching, grouping and access checks."""
from collections.abc import Sequence
from typing import Any

MAX_SONG_CANDIDATES = 10


def song_choice_message(
    rows: Sequence[Sequence[Any]],
    *,
    heading: str = "你要找的可能是：",
    suffix: str = "",
) -> str:
    if len(rows) > MAX_SONG_CANDIDATES:
        return f"找到 {len(rows)} 首相关歌曲，请输入更完整的关键词进行查询。"
    lines = [heading]
    for row in rows:
        if not row:
            continue
        title = str(row[1] if len(row) > 1 else "").strip() or f"id{row[0]}"
        lines.append(f"id{row[0]} {title}")
    return "\n".join(lines) + suffix
