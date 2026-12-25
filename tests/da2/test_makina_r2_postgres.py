"""Real native delivery, immutable receipts and a later gold upgrade with no SQLite fallback."""
import asyncio
import json
import os

import pytest
from test_growth_postgres import db, world  # noqa: F401 - reuse the isolated business fixtures

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def test_home_to_eligible_practice_confirmation_and_review(world, monkeypatch):  # noqa: F811
    from experience import iso
    from taiko_bot.makina import goal_rewards
    from taiko_bot.makina.reward_weeks import week_start
    from taiko_bot.makina.service import handle_text

    w = world()
    week = week_start(w.now)
    monkeypatch.setattr(goal_rewards, 'TABLES', ((week, goal_rewards.TABLES[0][1]),))

    def play(songs, score):
        w.now += 120
        for row in w.rows:
            if row['song_no'] in songs:
                row.update(stage_cnt=row['stage_cnt'] + 1, clear_cnt=row['clear_cnt'] + 1, high_score=score,
                           update_datetime=iso(w.now - 20))
        w.publish(w.now - 5)

    def send(command, key, *, fail=False):
        messages = []
        async def receive(body, verify, **options):
            verify()
            messages.append(body)
            if fail:
                raise TimeoutError
        asyncio.run(handle_text(w.fx.actor, command, w.fx.reader, w.engine, receive,
                                request_key=key, clock=lambda: w.now))
        return ''.join(messages)

    assert '适用目标' in send('makina', 'first')
    play({2, 16}, 945000)
    with pytest.raises(TimeoutError):
        send('makina', 'second', fail=True)
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute("SELECT count(*) FROM makina_visit").fetchone()[0] == 1
    assert '金色三重奏 2/3' in send('makina', 'second')
    assert not send('makina', 'second')
    assert '同时补齐' in send('makina 适用目标', 'eligible')
    play({10}, 910000)
    assert '还差 30,000 分' in send('makina 适用目标', 'normal')
    play({10}, 940000)
    output = send('makina 结算', 'gold')
    assert '金色三重奏 3/3' in output and '已获得 +15' in output
    assert '金合格' in send('makina 共同经历', 'history')
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute("SELECT count(*) FROM makina_visit").fetchone()[0] == 6
        assert tx.execute("SELECT count(*) FROM makina_visit_event WHERE request_key='gold'").fetchone()[0]
        assert tx.execute("SELECT count(*) FROM reward WHERE entitlement='continuous/weekly/three_golds'").fetchone()[0] == 1
        assert tx.execute('SELECT count(*) FROM weekly_reward_opportunity WHERE slot IS NOT NULL').fetchone()[0] == 3
    assert not w.path.exists()


def test_postgres_active_metrics_in_the_current_run(world, monkeypatch):  # noqa: F811
    from scripts.makina.visit_metrics import Window
    from scripts.makina.visit_metrics_postgres import read_lab
    from taiko_bot.makina.reward_weeks import week_start, WEEK
    from taiko_bot.makina.service import settle_for_sheet

    w = world()
    week = week_start(w.now)
    window = Window(week, week, week + 13 * WEEK)
    settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)
    initial = read_lab(window)
    assert initial['metrics']['recommendation_access']['eligible'] == 1
    assert initial['active_accounts'] == 0
    assert initial['coverage']['legacy_sheet_rows'] == 1
    asyncio.run(w.command('makina'))
    w.play()
    asyncio.run(w.command('makina 结算'))
    asyncio.run(w.command('makina 共同经历'))
    result = read_lab(window)
    assert result['metrics']['recommendation_access']['hits'] == 1
    assert result['metrics']['practice_return_7d']['hits'] == 1
    assert result['coverage']['exact_play_accounts'] == 1
    assert result['unchanged_share']['hits'] == 1
    assert result['active_accounts'] == 1
    assert result == read_lab(window)
    assert w.fx.player not in json.dumps(result)
    assert not w.path.exists()
    monkeypatch.setenv('TAIKO_DA2_MODE', 'production')
    with pytest.raises(ValueError, match='test database'):
        read_lab(window)


def test_postgres_held_sheet_retry_cannot_move_a_request_to_the_following_week(world):  # noqa: F811
    from hashlib import sha256

    from experience import iso
    from scripts.makina.visit_metrics import Window
    from scripts.makina.visit_metrics_postgres import read_lab
    from taiko_bot.makina.reward_weeks import week_start, WEEK
    from taiko_bot.makina.service import settle_for_sheet
    from taiko_bot.makina.visits import held_sheet

    w = world()
    week = week_start(w.now)
    window = Window(week + WEEK, week, week + 13 * WEEK)
    receipt = w.fx.store.held_receipt()
    ids, growth = json.loads(receipt['actions']), json.loads(receipt['growth'])
    request = sha256(b'new-then-held').hexdigest()
    w.fx.store.deliver(receipt['batch'], ids, record_sheet=True,
                       growth=dict(growth, request_key=request), timestamp=iso(w.now))
    settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)
    with w.fx.reader.grant(w.fx.actor) as grant:
        assert held_sheet(w.engine.ledger, grant.player_id, request, w.now + WEEK, grant.verify)
    followup = read_lab(window)
    assert followup['coverage']['repeated_sheet_rows'] == 1
    assert followup['coverage']['held_sheet_accounts'] == 0
    assert followup['metrics']['recommendation_access']['rate'] is None
    # A genuinely new owner lookup on the same sheet is a new delivery.
    with w.fx.reader.grant(w.fx.actor) as grant:
        other = sha256(b'another-query').hexdigest()
        assert held_sheet(w.engine.ledger, grant.player_id, other, w.now + WEEK + 1, grant.verify)
    followup = read_lab(window)
    assert followup['coverage']['held_sheet_accounts'] == 1
    assert followup['metrics']['recommendation_access']['rate'] == 0
    assert followup['active_accounts'] == 0


def test_hiroba_native_replies_reopen_frozen_displays_in_requested_order(world, monkeypatch):  # noqa: F811
    from taiko_bot.makina import goal_rewards
    from taiko_bot.makina.display_receipts import read_displays
    from taiko_bot.makina.reward_weeks import week_start

    w = world('hiroba')
    monkeypatch.setattr(goal_rewards, 'TABLES', ((week_start(w.now), goal_rewards.TABLES[0][1]),))
    with w.fx.reader.grant(w.fx.actor) as grant:
        actions = grant.actions()
        first, last = actions[0], actions[-1]
        root = w.path.parent
        requests = ((last, last['actionId']), (first, 'missing'), (first, first['actionId']),
                    (dict(last, sequence=last['sequence'] + 1), last['actionId']), (last, last['actionId']))
        assert read_displays(root, w.fx.player, requests) == [last, None, first, None, last]
        assert read_displays(root, 'other', requests) == [None] * len(requests)
    assert '更新hiroba' in asyncio.run(w.command('makina'))
    w.now += 3600
    w.publish(w.now - 5)
    asyncio.run(w.command('makina'))
    w.play()
    reply = asyncio.run(w.command('makina 结算'))
    assert '这段时间' in reply and '更新hiroba' in reply and 'taikoupdate' not in reply
    assert '这段时间' in asyncio.run(w.command('makina 共同经历'))
    assert not w.path.exists()
