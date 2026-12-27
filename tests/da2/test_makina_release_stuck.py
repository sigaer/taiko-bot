"""One confirmed six-week reply and the same raw timeline under growth RLS."""
import json
from types import SimpleNamespace

import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_audit import ONE, QQ, bind, publish, settle, sql
from test_makina_r2c_rc_goals import _start
from test_makina_r2c_transport_audit import _ask

pytestmark = pytest.mark.usefixtures('score_contracts', 'empty_score_database')


def _six_weeks(world, source):
    from taiko_bot.makina.release_calendar import WEEK
    from taiko_bot.makina.voice_book.practice import PRACTICE_WEEKS

    w = _start(world, source=source)
    _ask(w, ONE, 'makina', 'opening')
    for index in range(6):
        if index:
            w.now += WEEK
            # Hiroba needs a prior capture in this week to locate the change.
            publish(w)
            settle(w)
        publish(w, 2)
        result = _ask(w, ONE, 'makina 结算', f'week-{index}')
        assert any(line.render(dict(play=True, weeks=6)) in result.text for line in PRACTICE_WEEKS) == (index == 5)
    return w


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_reopen_review_and_other_platform_keep_the_same_single_delivery(world, source):
    w = _six_weeks(world, source)
    assert _ask(w, ONE, 'makina 结算', 'week-5') is None
    (reference,), = sql(w, "SELECT v.reference FROM makina_visit v JOIN makina_visit_event e "
                        "ON v.player=e.player AND v.request_key=e.request_key WHERE e.event_key LIKE ?",
                        'practice-weeks/%')
    assert len(set(json.loads(reference)['events'])) == 6
    publish(w, 2)
    _ask(w, ONE, 'makina 结算', 'again')
    before = sql(w, 'SELECT id,exp,sand,bond FROM reward ORDER BY id')
    summary = _ask(w, ONE, 'makina 共同经历', 'summary')
    assert '本页 3 条记录' in summary.text and summary.text.count('合成曲 2') == 1
    expand = dict(summary.controls)['查看明细']
    assert expand == 'makina 共同经历 明细 1'
    detail = _ask(w, ONE, expand, 'detail')
    assert detail.text.count('合成曲 2') == 3
    next_page = dict(detail.controls)['下一页']
    assert next_page == 'makina 共同经历 明细 2'
    from legacy_buttons import old_actions
    legacy = old_actions(w, detail, actor=ONE, event=SimpleNamespace(group_id='lab'))['下一页']
    events = [json.loads(row[0])['events'] for row in sql(w, "SELECT reference FROM makina_visit WHERE page='共同经历'")]
    assert len(events) == 2 and events[0] == events[1] and len(events[0]) == 3
    page = _ask(w, ONE, next_page, 'page-two')
    assert '练习明细 · 第 2/3 页' in page.text and page.text.count('合成曲 2') == 3
    assert dict(page.controls)['返回概览'] == 'makina 共同经历 2'
    altered = _ask(w, ONE, legacy.replace('明细 2', '明细 3'), 'altered')
    assert '失效' in altered.text and not altered.card
    bind(w, QQ)
    stale = _ask(w, QQ, legacy, 'foreign-button')
    assert '失效' in stale.text and '合成曲 2' not in stale.text and not stale.card
    assert '合成曲 2' not in _ask(w, QQ, 'makina 共同经历 明细', 'foreign').text
    assert sql(w, 'SELECT id,exp,sand,bond FROM reward ORDER BY id') == before
    assert sql(w, "SELECT COUNT(*) FROM makina_visit_event WHERE event_key LIKE ?", 'practice-weeks/%') == [(1,)]
    assert sql(w, "SELECT COUNT(slot) FROM weekly_reward_opportunity") == [(6,)]
    assert not sql(w, 'SELECT 1 FROM practice_target') and not w.path.exists()


def test_six_week_witnesses_stay_bounded_with_one_hundred_thousand_older_plays(world, db, monkeypatch):
    from test_makina_r2_cost import _analyze, _read_cost, _touched, SPEC
    from taiko_bot.makina import shared_experience
    from taiko_bot.makina.release_calendar import ANCHOR
    from taiko_bot.makina.shared_experience_query import earlier_weeks

    w = _six_weeks(world, 'wahlap')
    conn, run = db
    with w.fx.reader.grant(ONE) as grant, w.engine.ledger.snapshot() as tx:
        item, = shared_experience.recent(tx, grant, w.now, limit=1)
        expected = earlier_weeks(tx, grant, w.now, item, 5)
        assert len(expected) == 5
    # Fill only the isolated run after all settlement, so the probe itself is measured.
    with conn, conn.cursor() as cur:
        cur.execute("""INSERT INTO growth.practice_event(run_id,id,player,chart,kind,event_key,publication,
                       grade,occurred_at,reward_week,spec,detail,observed_at)
                       SELECT %s,-n,%s,'song:2:course:4','play','qa/'||n,'old/'||n,'A',%s,%s,%s,'{}',%s
                       FROM generate_series(1,100000) AS n""", (run, w.fx.player, ANCHOR, ANCHOR, SPEC, ANCHOR))
    _analyze(conn)
    with w.fx.reader.grant(ONE) as grant, w.engine.ledger.snapshot() as tx, _read_cost(monkeypatch) as plans:
        assert earlier_weeks(tx, grant, w.now, item, 5) == expected
    touched = [r[0] for p in plans for r in _touched(p['Plan']) if r[2] == 'practice_event']
    assert touched and max(touched) < 500, touched


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_partial_history_never_offers_a_pending_play_for_the_checklist(world, monkeypatch, source):
    from test_makina_r2c_recovery import interrupt
    from taiko_bot.makina.native import NativeGrant

    # An open target may give a provisional endpoint while a missing parent
    # on a self-only chart simply waits for recovery. Neither issues new goals.
    w = _start(world, source=source, offer=True)
    issued = sql(w, "SELECT id FROM practice_target ORDER BY id")
    assert issued
    _ask(w, ONE, 'makina', 'opened')
    publish(w, 2)
    _ask(w, ONE, 'makina 结算', 'known')
    publish(w, 1, count=18)
    missing = w.fx.publication['commitId']
    publish(w, 1, count=14)
    with monkeypatch.context() as hidden:
        interrupt(hidden, missing)
        hidden.setattr(NativeGrant, 'evidence_series', lambda *args, **kw: None)
        first = _ask(w, ONE, 'makina 结算', 'unknown')
        assert sql(w, 'SELECT COUNT(*) FROM practice_evidence_gap') == [(1,)]
        if source == 'wahlap':
            assert '部分练习记录待核实' in first.text
        else:
            # No dated endpoint. A missing publication is not a substitute for a receipt.
            assert '还没核实到新的游玩记录' in first.text
            assert not sql(w, 'SELECT id FROM practice_event WHERE chart=?', 'song:1:course:4')
        publish(w, 1, count=15)
        settle(w)
        events = sql(w, "SELECT id FROM practice_event WHERE chart=? AND kind='play' ORDER BY id", 'song:1:course:4')
        expected = {'wahlap': 2, 'hiroba': 1}[source]
        assert len(events) == expected
        paid = sql(w, 'SELECT id,exp,sand,bond FROM reward ORDER BY id')
        for i, (event,) in enumerate(events):
            _ask(w, ONE, f'makina 加入清单 自主 {event}', f'pending-{i}')
        assert not sql(w, 'SELECT 1 FROM practice_checklist')
        for cmd in ('makina 共同经历', 'makina 共同经历 明细'):
            assert _ask(w, ONE, cmd, cmd).text.count('记录待核实') == expected
        free = _ask(w, ONE, 'makina 自主练习', 'own')
        assert '合成曲 1' not in free.text and '合成曲 2' in free.text
        _ask(w, ONE, dict(free.controls)['加入第 1 首'], 'add')
        assert sql(w, 'SELECT chart,target_id FROM practice_checklist') == [('song:2:course:4', None)]
        assert sql(w, 'SELECT id,exp,sand,bond FROM reward ORDER BY id') == paid
    publish(w)
    settle(w)
    assert not sql(w, 'SELECT 1 FROM practice_evidence_gap')
    assert set(paid) <= set(sql(w, 'SELECT id,exp,sand,bond FROM reward'))
    assert sql(w, "SELECT id FROM practice_target ORDER BY id") == issued
