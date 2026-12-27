"""Letters and the next-session list on PostgreSQL: writes, revision, retries and account scope."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import os

import pytest
from test_growth_postgres import db, world  # noqa: F401 - reuse the isolated business fixtures

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def test_letter_list_practice_feedback_and_late_revision(world):  # noqa: F811
    from experience import iso
    from taiko_bot.makina import checklist
    from taiko_bot.makina.qq import parse
    from taiko_bot.makina.reward_weeks import WEEK, week_start
    from taiko_bot.makina.service import handle_text, settle_for_sheet

    w = world()

    def play(song, score, *, at=None):
        w.now += 120
        row = w.rows[song - 1]
        row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1, high_score=score,
                   update_datetime=iso(at or w.now - 20))
        w.publish(w.now - 5)
        settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def send(command, key=None):
        messages = []
        async def receive(body, verify, **options):
            verify()
            messages.append(body)
        asyncio.run(handle_text(w.fx.actor, command, w.fx.reader, w.engine, receive, request_key=key,
                                clock=lambda: w.now))
        return ''.join(messages)

    def rows(query):
        with w.engine.ledger.snapshot() as tx:
            return [tuple(row) for row in tx.execute(query)]

    settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)
    play(10, 898900)
    play(2, 945000)
    w.now = week_start(w.now) + WEEK + 3600
    first = send('makina 回信', 'letter')
    assert '一起练了 2 张不同的谱面' in first and '还差 1,100 分' in first
    assert not send('makina 回信', 'letter')
    stored = rows('SELECT * FROM makina_review')
    assert first.count('回忆解锁 · 第一封回信') == 1
    assert send('makina 回信') == first.removesuffix('\n本次收获\n回忆解锁 · 第一封回信')
    assert rows('SELECT * FROM makina_review') == stored
    play(6, 830000, at=week_start(w.now) - 1800)
    assert '补记' in send('makina 回信')
    assert rows("SELECT revision FROM makina_review WHERE kind='week'") == [(2,)]

    frozen = [rows(f'SELECT * FROM {table} ORDER BY id') for table in ('reward', 'practice_target', 'practice_event')]
    # A sheet may include a separate replay on the same chart. Ask for the
    # score/rank goal by its own id, never the last row sharing the chart.
    targets = rows("SELECT spec::jsonb->>'chart',id,status FROM practice_target "
                   "WHERE spec::jsonb->>'category'='score_growth' ORDER BY id")
    ids = {chart: number for chart, number, status in targets if status == 'offered'}
    golden = next(number for chart, number, status in targets if chart == 'song:2:course:4' and status == 'completed')
    songs = [f'song:{song}:course:4' for song in (10, 12, 4)]
    assert all(chart in ids for chart in songs)

    def add(chart):
        number = golden if chart == 'golden' else ids[chart]
        with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.transaction() as tx:
            return checklist.act(tx, grant, parse(f'makina 加入清单 目标 {number}'), w.now)
    with ThreadPoolExecutor(3) as pool:
        codes = list(pool.map(add, [*songs, 'golden'] * 2))
    # A goal already at gold is refused, whichever writer comes first. The others lose nothing.
    assert sorted(codes) == ['added/1', 'added/2', 'added/3', 'already/1', 'already/2', 'already/3',
                             'finished', 'finished']
    assert sorted(code for code in codes if code.startswith('added')) == ['added/1', 'added/2', 'added/3']
    assert '最前面' in send('makina 清单上移 3')
    order = rows('SELECT chart FROM practice_checklist ORDER BY position')
    send('makina 清单上移 3')
    assert rows('SELECT chart FROM practice_checklist ORDER BY position') == order
    assert '移出来了' in send('makina 移出清单 3') and '已经不在清单里' in send('makina 移出清单 3')
    assert rows("SELECT subject FROM makina_visit WHERE page='清单' ORDER BY id") == [
        ('edit',), ('list',), ('edit',), ('list',)]
    assert [rows(f'SELECT * FROM {table} ORDER BY id') for table in
            ('reward', 'practice_target', 'practice_event')] == frozen
    remaining = {row[0] for row in rows('SELECT chart FROM practice_checklist')}
    if songs[0] not in remaining:
        send(f'makina 加入清单 目标 {ids[songs[0]]}')
    play(10, 900500)
    assert '目标达成，最佳多了 1,600 分' in send('makina 清单')
    send('makina 延续清单')
    assert songs[0] not in {row[0] for row in rows('SELECT chart FROM practice_checklist')}
    send('makina 确认清空清单')
    assert rows('SELECT * FROM practice_checklist') == []
    send('makina 加入清单 推荐')
    added = rows('SELECT target_id FROM practice_checklist ORDER BY position')
    assert len(added) >= 2
    send('makina 加入清单 推荐')
    assert rows("SELECT subject FROM makina_visit WHERE page='清单' ORDER BY id DESC LIMIT 2") == [
        ('list',), ('add/' + '/'.join(str(n) for n, in added),)]
    assert '个人最佳' in send('makina 月报') or '月报' in send('makina 月报')
    from scripts.makina.visit_metrics import Window
    from scripts.makina.visit_metrics_postgres import read_lab
    monday = week_start(w.now)
    result = read_lab(Window(monday, monday, monday + 4 * WEEK))
    assert result['letter_to_list']['eligible'] == 1
    assert result['letter_to_play']['eligible'] == 1
    assert send('makina')
    assert not w.path.exists()


def test_unproven_play_newest_headline_and_named_history(world):  # noqa: F811
    from experience import iso
    from taiko_bot.makina.service import handle_text, settle_for_sheet

    w, day = world(), 86400

    def send(command):
        messages = []
        async def receive(body, verify, **options):
            verify()
            messages.append(body)
        asyncio.run(handle_text(w.fx.actor, command, w.fx.reader, w.engine, receive, clock=lambda: w.now))
        return ''.join(messages)

    def play(song, score, at):
        row = w.rows[song - 1]
        row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1, high_score=score,
                   update_datetime=iso(at) if at else None)

    def settle():
        w.publish(w.now - 5)
        settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)

    def pages():
        with w.engine.ledger.snapshot() as tx:
            return [tuple(row) for row in tx.execute("SELECT item_id FROM growth_memory WHERE kind='checklist'")]

    settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)
    with w.engine.ledger.snapshot() as tx:
        number = tx.execute("SELECT id FROM practice_target WHERE json_extract(spec,'$.chart')=? ORDER BY id",
                            ('song:10:course:4',)).fetchone()[0]
    assert '编号 1' in send(f'makina 加入清单 目标 {number}')
    w.now += day
    play(10, 900500, None)
    settle()
    assert '拿到金合格' not in send('makina 清单') and '目标达成' not in send('makina 清单')
    send('makina 确认清空清单')
    assert not pages()

    # One sync with an old, louder play and today's. The headline is today's.
    old = w.now + day
    w.now += 20 * day
    play(2, 960000, old)
    play(12, 830000, w.now - 60)
    settle()
    headline = send('makina 结算')
    assert '830,000' in headline and '960,000' not in headline
    assert '经验和星砂各 +' in send('makina 历史') + send('makina 历史 2')
