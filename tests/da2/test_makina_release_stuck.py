"""One confirmed six-week reply and the same raw timeline under growth RLS."""
import json
import re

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
    assert re.fullmatch(r'makina 共同经历 明细 1 ~[0-9a-f]{16}', expand)
    detail = _ask(w, ONE, expand, 'detail')
    assert detail.text.count('合成曲 2') == 3
    next_page = dict(detail.controls)['下一页']
    assert re.fullmatch(r'makina 共同经历 明细 2 ~[0-9a-f]{16}', next_page)
    events = [json.loads(row[0])['events'] for row in sql(w, "SELECT reference FROM makina_visit WHERE page='共同经历'")]
    assert len(events) == 2 and events[0] == events[1] and len(events[0]) == 3
    page = _ask(w, ONE, next_page, 'page-two')
    assert '练习明细 · 第 2/3 页' in page.text and page.text.count('合成曲 2') == 3
    assert re.fullmatch(r'makina 共同经历 2 ~[0-9a-f]{16}', dict(page.controls)['返回概览'])
    altered = _ask(w, ONE, next_page.replace('明细 2', '明细 3'), 'altered')
    assert '失效' in altered.text and not altered.card
    bind(w, QQ)
    stale = _ask(w, QQ, next_page, 'foreign-button')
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
