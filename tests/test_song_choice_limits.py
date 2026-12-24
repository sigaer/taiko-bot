"""Song disambiguation must stay bounded across score command paths."""
import re
from types import SimpleNamespace

import pytest

from taiko_application.commands import CommandContext
from taiko_application.commands.prepared_score import select_score
from taiko_application.commands.score import execute_score
from taiko_application.song_choices import song_choice_message
from taiko_bot.runtime.player.scoreline_query import song_choice_message as scoreline_message


@pytest.mark.parametrize("count", [10, 11, 1000])
def test_score_choices(count):
    rows = [(i, f"Track {i}") for i in range(1, count + 1)]
    legacy = execute_score(
        CommandContext(match=re.fullmatch(r"tinfo (.+)", "tinfo a")),
        SimpleNamespace(queryMusic=lambda _: rows, _is_rejected_fuzzy_query_result=lambda _: False),
    )
    native = select_score(True, rows)
    assert legacy == native
    if count == 10:
        lines = ["你要找的可能是："] + [f"id{i} Track {i}" for i in range(1, 11)]
        assert native.payload.splitlines() == lines
        assert scoreline_message(rows).splitlines() == lines + ["请用歌曲 id 或更完整的别名查询。"]
    else:
        summary = f"找到 {count} 首相关歌曲，请输入更完整的关键词进行查询。"
        assert native.payload == scoreline_message(rows) == summary
        assert song_choice_message(rows, heading="你要猜的可能是以下歌曲：") == summary
