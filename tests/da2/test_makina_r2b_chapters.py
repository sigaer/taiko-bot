"""Chapter rows, revisions, the habit switch and share cards on PostgreSQL, with no SQLite fallback."""
import asyncio
from datetime import datetime
import json
import os

import pytest
from test_growth_postgres import db, world  # noqa: F401 - reuse the isolated business fixtures

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def test_finished_periods_are_kept_revised_and_shared(world):  # noqa: F811
    from experience import iso
    from taiko_bot.makina import chapters
    from taiko_bot.makina.reward_weeks import SHANGHAI

    def stamp(text):
        return int(datetime.fromisoformat(text).replace(tzinfo=SHANGHAI).timestamp())

    w = world()

    def play(song, score, when, synced=None):
        w.now = stamp(synced or when) + 600
        row = next(row for row in w.rows if row['song_no'] == song)
        row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1, high_score=score,
                   update_datetime=iso(stamp(when)))
        w.publish(w.now - 5)
        return asyncio.run(w.command('makina 结算'))

    def ask(text, when=None):
        w.now = stamp(when) if when else w.now
        return asyncio.run(w.command(text))

    def rows(kind):
        with w.engine.ledger.snapshot() as tx:
            return [dict(row) for row in tx.execute(
                'SELECT * FROM makina_review WHERE kind=? ORDER BY start_at', (kind,))]

    ask('makina')
    play(2, 823400, '2027-02-03 19:00')
    play(10, 905000, '2027-02-10 19:00')
    ask('makina', '2027-03-30 10:00')
    prologue, first = rows('season')
    assert (prologue['start_at'], first['start_at'], first['revision']) == (
        chapters.SEASON_ANCHOR - chapters.SEASON, chapters.SEASON_ANCHOR, 1)
    assert json.loads(first['payload'])['records'] == 2
    assert '练习记录 2 条' in ask('makina 季度 1')
    play(12, 830000, '2027-03-24 19:00', '2027-04-06 10:00')
    updated = rows('season')[1]
    assert (updated['revision'], json.loads(updated['payload'])['records']) == (2, 3)
    assert '补进了晚到的练习记录' in ask('makina 季度 1')
    ask('makina', '2027-12-06 10:00')
    letter, = rows('year')
    assert '1 周年' in ask('makina 周年')
    assert (letter['start_at'], letter['end_at']) == (stamp('2026-12-01'), stamp('2027-12-01'))
    assert '开始记录' in ask('makina 成长对照')
    assert '已关闭' in ask('makina 习惯提示 关')
    assert '已关闭' in ask('makina 习惯提示')
    assert '已打开' in ask('makina 习惯提示 开')
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as tx:
        for kind, number in (('季度', 1), ('周年', None)):
            card = chapters.share_card(tx, grant, kind, number, w.now)
            assert card.shared and w.fx.player not in repr(card)
        tuple(chapters.hints(tx, grant, {}, w.now))
    assert not w.path.exists()
