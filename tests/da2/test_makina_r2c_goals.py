"""Only a private PostgreSQL lab. No filesystem or network recommendation services."""
import json
import os
from statistics import median
from time import perf_counter

import pytest
from test_growth_postgres import db, execute, world, _reject_legacy  # noqa: F401

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def _full(tx, player, week, chart, issued, targets):
    """Compare with the original materialization of every matching fact."""
    tx.execute('SELECT chart,observation FROM practice_observation WHERE player=? AND chart=?',
               (player, chart)).fetchall()
    tx.execute('SELECT chart,slot FROM weekly_reward_opportunity WHERE player=? AND week=? AND chart=?',
               (player, week, chart)).fetchall()
    history = tx.execute("""SELECT chart,kind,COALESCE(occurred_at,interval_start),
        json_extract(detail,'$.current_observation.binding'),
        json_extract(detail,'$.current_observation.source'),
        json_extract(detail,'$.current_observation.rawChart')
        FROM practice_event WHERE player=? AND chart=? AND kind IN ('play','growth-pb','growth-flag','growth-crown')
        AND COALESCE(occurred_at,interval_start)>=?""", (player, chart, issued)).fetchall()
    for target in targets:
        base = target['baseline']
        expected = {kind for _, kind, stamp, binding, source, raw in history
                    if stamp > target['started_at'] and binding == base['binding']
                    and source == base['source'] and raw == base.get('rawChart')}
        assert target['facts'] == expected


def test_reexposure_in_a_second_native_scope_has_no_new_entitlement(world):  # noqa: F811
    from experience import iso
    from test_native import action
    from taiko_bot.makina.held_progress import read
    from taiko_bot.makina.release_calendar import ANCHOR
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding

    w = world(self_selected=True)
    w.now = ANCHOR + 600
    w.rows.append(dict(song_no=1, level=4, stage_cnt=8, high_score=899500, best_score_rank=4, clear_cnt=1,
                       full_combo_cnt=0, dondaful_combo_cnt=0, crown='silver', update_datetime=iso(w.now - 300)))
    first = w.fx.actor

    def issue(action_id):
        w.publish(w.now - 20)
        execute(w)
        w.fx.offer([dict(action(1), actionId=action_id, currentScore=899500, status='当前分数')])
        w.deliver()
        state = execute(w, page_name='任务')
        assert len(state['missions']) == 2
        return state['missions'][0]

    original = issue('first')
    assert original['progress']['state'] == 'pending'
    w.now += 300
    w.fx.actor = 'qq_official:qa-second'
    mutate_bot_binding(w.fx.actor, 'upsert', value=w.fx.player, source='wahlap', connection_factory=_reject_legacy)
    second = issue('repeat')
    for field in ('id', 'spec', 'goal_key', 'started_at', 'baseline'):
        assert second[field] == original[field]
    assert second['progress']['display_only']
    with w.fx.reader.grant(w.fx.actor) as grant:
        sheet = grant._batch.held_sheet()
        assert read(grant, w.path, sheet['batchId'], ['repeat'], w.now)['repeat']['display_only']
    w.play()
    for _ in range(2):
        execute(w)
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute("SELECT COUNT(*) FROM reward WHERE kind='GoalReward'").fetchone()[0] == 0
    w.fx.actor = first
    for _ in range(2):
        execute(w)
    with w.engine.ledger.snapshot() as tx:
        assert tx.execute("SELECT exp,sand FROM reward WHERE kind='GoalReward'").fetchall() == [(10, 10)]
        assert tx.execute('SELECT slot,growth FROM weekly_reward_opportunity').fetchall() == [(1, 8)]
    assert not w.path.exists()


def test_practice_facts_stop_at_a_matching_endpoint_and_retain_scope(world, db):  # noqa: F811
    from taiko_bot.makina.practice_progress import attach_facts, read_baseline
    from taiko_bot.makina.reward_weeks import week_start

    w = world()
    state = execute(w, page_name='任务')
    row = state['missions'][0]
    base = read_baseline(row['baseline'])
    chart, issued = row['spec']['chart'], row['started_at']
    player, week = w.fx.player, week_start(w.now)
    conn, run = db
    size = int(os.getenv('R2C_GOAL_ROWS', '8192'))
    assert 2 <= size <= 100000
    # These synthetic endpoints exercise only the read projection. Never settle them.
    detail = json.dumps(dict(current_observation={k: base[k] for k in ('binding', 'source', 'rawChart')}))
    with conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO growth.practice_event
            (run_id,id,player,chart,kind,event_key,publication,grade,occurred_at,
             interval_start,interval_end,spec,detail,observed_at)
            SELECT %s,-n,%s,%s,CASE WHEN n=1 THEN 'growth-flag' ELSE 'play' END,'fill/'||n,'pub/'||n,'B',
            CASE WHEN n>1 THEN %s END, %s, %s, '{}',%s,%s FROM generate_series(1,%s) n""",
                    (run, player, chart, issued + 1, issued + 2, issued + 4, detail, issued + 5, size))
        cur.execute('ANALYZE growth.practice_event')
    with w.engine.ledger.snapshot() as tx:
        if os.getenv('R2C_PLANS'):
            class Plan:
                postgres = True

                @staticmethod
                def execute(query, args):
                    if query.startswith('WITH starts'):
                        for line, in tx.execute('EXPLAIN (ANALYZE, BUFFERS) ' + query, args):
                            if not any(token in line for token in ('Cond:', 'Filter:')):
                                print(line)
                    return tx.execute(query, args)

            attach_facts(Plan, player, week, [row])
        targets = [dict(row, started_at=issued + i) for i in range(3)]
        for key in ('binding', 'source', 'rawChart'):
            targets.append(dict(row, baseline=dict(base, **{key: 'other'})))
        attach_facts(tx, player, week, targets)
        assert [t['facts'] for t in targets] == [
            {'play', 'growth-flag'}, {'growth-flag'}, set(), set(), set(), set()]
        _full(tx, player, week, chart, issued, targets)
        samples, full = [], []
        for _ in range(5):
            start = perf_counter()
            attach_facts(tx, player, week, [row])
            samples.append((perf_counter() - start) * 1000)
            assert row['facts'] == {'play', 'growth-flag'}
            if os.getenv('R2C_GOAL_ROWS'):
                start = perf_counter()
                _full(tx, player, week, chart, issued, [row])
                full.append((perf_counter() - start) * 1000)
        print('R2C_GOAL_ROWS', size, 'P50_ms', round(median(samples), 3),
              'full_P50_ms', round(median(full), 3) if full else 'not profiled')


def test_held_sheet_and_period_reviews_use_independent_clocks(world):  # noqa: F811
    from experience import iso
    from test_native import action
    from test_r2b_goals import crown, specialist
    from test_r2c_practice import Practice
    from taiko_bot.makina import chapter_evidence, correspondence
    from taiko_bot.makina.display_catalog import load_catalog
    from taiko_bot.makina.held_progress import read
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK
    from taiko_bot.portfolio import presentation

    case = Practice()
    case.w = w = world(self_selected=True)
    monday = ANCHOR + WEEK
    w.now = monday - 600
    w.rows.extend(dict(song_no=i, level=4, stage_cnt=8, high_score=820000, best_score_rank=4, clear_cnt=1,
                       full_combo_cnt=0, dondaful_combo_cnt=0, crown='silver', update_datetime=iso(w.now - 300))
                  for i in range(1, 5))
    w.publish(w.now - 10)
    execute(w)
    goals = [action(1), crown(2), specialist(3), crown(4)]
    w.fx.offer([dict(item, currentScore=820000, status='当前分数') for item in goals])
    w.deliver()
    execute(w)
    case.sync()
    execute(w)
    # Only the fourth PB fits the last pair. Its grade and PB straddle the week.
    for index, row in enumerate(w.rows):
        row['highscore_datetime'] = iso(monday - 1 if index == 3 else w.now - 30)
    case.sync(1, 2, 3, 4, seconds=316, high_score=960000, best_score_rank=7, full_combo_cnt=1, crown='gold')
    for _ in range(2):
        execute(w)
    with w.fx.reader.grant(w.fx.actor) as grant:
        sheet = grant._batch.held_sheet()
        ids = [a['actionId'] for a in sheet['displayActions']]
        held = read(grant, w.path, sheet['batchId'], ids, w.now)
        cards = [card for section in presentation.project_held(sheet, held).sections for card in section.cards]
        assert {card.chart_id for card in cards if card.done} == {f'song:{i}:course:4' for i in (2, 3, 4)}
        assert {card.chart_id for card in cards if card.golden} == {'song:4:course:4'}
        assert next(card for card in cards if card.chart_id == 'song:1:course:4').reference
        catalog = load_catalog(grant._songs, grant.catalog_revision, grant.source)
        with w.engine.ledger.snapshot() as tx:
            player, end = grant.player_id, monday + WEEK
            assert tx.execute("SELECT sum(exp),sum(sand) FROM reward WHERE kind='GoalReward'").fetchone() == (30, 30)
            assert tx.execute('SELECT count(slot) FROM weekly_reward_opportunity').fetchone()[0] == 4
            rows, unsure = correspondence._collect(tx, player, monday, end)
            body, moments = correspondence._body(tx, grant, 'week', rows, unsure, monday, end, end, catalog)
            assert body['counts'] == dict(charts=4, goals=3, golds=0, unsure=0)
            assert len(moments) == 4 and all(m['crown'] and not m['pb'] and not m['gold'] for m in moments)
            week = chapter_evidence.summarize(tx, grant, monday, end, end)
            assert (week['goals'], week['golds'], week['bests'], week['crowns']) == (3, 0, 0, [['full_combo', 4]])
            both = chapter_evidence.summarize(tx, grant, monday - WEEK, end, end)
            assert (both['goals'], both['golds'], both['bests']) == (3, 1, 1)
    assert not w.path.exists()
