"""Read-only MyDon comparison for the isolated DA2 adapter test runtime.

Call verify_card(source) after application startup. No account names, message
credentials, legacy paths or player documents are needed in the test tree.
"""
from collections import Counter
from unittest.mock import patch

from da2.runtime import run_id, session


def expected_cells(source):
    """Use the sealed score rows directly, independently of the application readers."""
    with session("catalog", readonly=True) as cur:
        cur.execute(
            """SELECT attributes->>'id' FROM catalog.item
               WHERE run_id=%s AND name='song_data.json' AND attributes->>'shelf_status'='0'""",
            (run_id(),),
        )
        available = {row[0] for row in cur}

    with session("score", readonly=True) as cur:
        cur.execute(
            """SELECT integer_value FROM score.field_value JOIN score.current_seal
               USING(run_id,partition_key,source_id,digest)
               WHERE run_id=%s AND source_id=%s AND path='/achievement/count_level'""",
            (run_id(), source),
        )
        (difficulty,) = cur.fetchone()
        cur.execute(
            """SELECT song_no,level,stage_cnt,clear_cnt,full_combo_cnt,dondaful_combo_cnt,best_score_rank
               FROM score.chart_score JOIN score.current_seal USING(run_id,partition_key,source_id,digest)
               WHERE run_id=%s AND source_id=%s ORDER BY ordinal""",
            (run_id(), source),
        )
        rows = list(cur)

    plays = sum(row[2] or 0 for row in rows)
    charts = {(song, level): values for song, level, _, *values in rows if song in available and 1 <= level <= 5}
    crowns, grades = Counter(), Counter()
    for (_, level), (clear, full, perfect, rank) in charts.items():
        if perfect or full or clear:
            category = 2 if perfect else 1 if full else 0
            crowns[category, level] += 1
        if difficulty == level or (difficulty == 5 and level == 4):
            grades[rank if rank in range(2, 9) else 0] += 1

    if not charts or not crowns or not plays:
        raise AssertionError("Select a nonempty acceptance sample with playable results")
    cells = [crowns[c, level] for c in range(3) for level in range(1, 6)]
    return cells + [grades[r] for r in (8, 7, 6, 5, 4, 3, 2, 0)] + [plays]


def verify_card(source):
    from taiko_store.publication import PublicationStore
    from taiko_bot.runtime.player.center.display_support import draw_dress as card

    expected = expected_cells(source)
    store = PublicationStore("/tmp/da2/userdata", source, read_only=True)
    with store.shared():
        profile = store.reader().decoded()
    with patch.object(card, "_draw_text_center", wraps=card._draw_text_center) as draw:
        card.render_my_don_image(int(source), userdata=profile)
    actual = [int(c.args[2]) for c in draw.call_args_list if str(c.args[2]).isdigit()][-24:]
    if actual != expected:
        raise AssertionError(f"Expected {expected}, drew {actual}")
    return actual
