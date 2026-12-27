"""Checklist feedback and scoped buttons on native SLIM publications in the private PG lab."""
import os

import pytest
from test_growth_postgres import db, world  # noqa: F401
from test_makina_r2c_audit import ONE, QQ, bind, publish, settle, sql
from test_makina_r2c_transport_audit import _ask

pytestmark = [pytest.mark.usefixtures('score_contracts'), pytest.mark.skipif(
    not os.getenv('DA2_TEST_SOCKET'), reason='requires private DA2 test cluster')]


def _start(world, *, source='wahlap', offer=False):
    from experience import iso
    from test_native import action
    from taiko_bot.makina.release_calendar import ANCHOR

    w = world(source, self_selected=True)
    w.now = ANCHOR + 600
    w.rows = [dict(song_no=i, level=4, stage_cnt=8, high_score=899590 if i == 1 else 820000,
                   best_score_rank=4, clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0,
                   crown='silver', update_datetime=iso(w.now - 300)) for i in (1, 2)]
    w.publish(w.now - 20)
    settle(w)
    if offer:
        w.fx.offer([dict(action(1), currentScore=899590, status='当前分数')])
        w.deliver()
        settle(w)
    return w


def _button(w, key):
    choices = _ask(w, ONE, 'makina 适用目标', key)
    return dict(choices.controls)['加入第 1 首']


def test_existing_target_waits_for_original_scope_and_old_remove_button_expires(world):  # noqa: F811
    w = _start(world, offer=True)
    added = _ask(w, ONE, _button(w, 'choices'), 'add')
    assert '延续 · 编号 1' in added.text and '还差 410 分' in added.text
    original = sql(w, 'SELECT * FROM practice_checklist')
    bind(w, QQ)
    publish(w)
    settle(w, QQ)
    publish(w, 1, score=950000)
    other = _ask(w, QQ, 'makina 清单', 'second')
    assert '暂不可用' in other.text
    assert not any(word in other.text for word in ('合成曲 1', '延续 ·', '899,590', '950,000', '最佳多了'))
    from legacy_buttons import old_actions
    from types import SimpleNamespace
    assert dict(other.controls)['移出编号 1'] == 'makina 移出清单 1'
    remove = old_actions(w, other, actor=QQ, event=SimpleNamespace(group_openid='lab'))['移出编号 1']
    assert ' ~' in remove
    _ask(w, QQ, 'makina 延续清单', 'keep')
    assert sql(w, 'SELECT * FROM practice_checklist') == original
    assert not sql(w, "SELECT 1 FROM reward WHERE kind='GoalReward'")
    expired = _ask(w, ONE, remove, 'stale')
    assert '失效' in expired.text and not expired.card
    assert _ask(w, ONE, remove, 'stale') is None
    assert '拿到金合格' in _ask(w, ONE, 'makina 清单', 'return').text
    assert sql(w, 'SELECT * FROM practice_checklist') == original
    assert sql(w, "SELECT exp,sand FROM reward WHERE kind='GoalReward'") == [(10, 10)]
    assert sql(w, 'SELECT slot,growth FROM weekly_reward_opportunity') == [(1, 8)]
    assert not w.path.exists()


@pytest.mark.parametrize('source', ['wahlap', 'hiroba'])
def test_self_selected_gain_ignores_metadata_edits_and_cannot_sign_goals(world, source):  # noqa: F811
    w = _start(world, source=source)
    publish(w, 2, score=850000)
    entry = dict(_ask(w, ONE, 'makina 自主练习', 'choose').controls)['加入第 1 首']
    assert '加入清单 自主' in entry
    assert '自选 · 编号 1' in _ask(w, ONE, entry, 'add').text
    assert _ask(w, ONE, entry, 'add') is None
    publish(w)
    settle(w)
    publish(w, 2, score=860000)
    settle(w)
    w.rows[1].update(high_score=960000)
    publish(w)
    settle(w)
    publish(w, 2)
    after = _ask(w, ONE, 'makina 清单', 'review')
    assert '最佳多了 10,000 分' in after.text and '110,000' not in after.text
    assert sql(w, 'SELECT role,target_id FROM practice_checklist') == [('free', None)]
    assert sql(w, 'SELECT slot,growth FROM weekly_reward_opportunity') == [(1, 8)]
    assert not sql(w, 'SELECT 1 FROM practice_target')
    assert not sql(w, "SELECT 1 FROM reward WHERE kind='GoalReward'")
    assert not w.path.exists()


def test_remote_gold_is_a_challenge_even_on_an_old_continue_entry(world):  # noqa: F811
    w = _start(world, offer=True)
    publish(w, 1, score=900000)
    settle(w)
    manual = _ask(w, ONE, _button(w, 'choices'), 'manual')
    assert '挑战 · 编号 1' in manual.text and '还差 40,000 分' in manual.text
    with w.engine.ledger.transaction() as tx:
        tx.execute("UPDATE practice_checklist SET role='continue', origin='goal/1' WHERE player=?", (w.fx.player,))
    old = sql(w, 'SELECT * FROM practice_checklist')
    paid = sql(w, 'SELECT * FROM reward ORDER BY id')
    for command in ('延续', '热身'):
        page = _ask(w, ONE, 'makina 加入清单 ' + command, command)
        assert '暂时没有适合这样练的推荐目标' in page.text and '挑战 · 编号 1' in page.text
    assert sql(w, 'SELECT * FROM practice_checklist') == old
    assert sql(w, 'SELECT * FROM reward ORDER BY id') == paid
    assert not w.path.exists()


def test_play_between_two_other_platform_visits_stays_visible_to_owner(world):  # noqa: F811
    w = _start(world)
    publish(w, 2, score=850000)
    add = dict(_ask(w, ONE, 'makina 自主练习', 'choose').controls)['加入第 1 首']
    _ask(w, ONE, add, 'add')
    bind(w, QQ)
    publish(w)
    settle(w, QQ)
    for i, actor in enumerate((QQ, ONE, QQ)):
        publish(w, 2, score=860000 + i * 1000)
        page = _ask(w, actor, 'makina 清单', f'visit-{i}')
        if actor == QQ:
            assert '暂不可用' in page.text and '合成曲' not in page.text
    final = _ask(w, ONE, 'makina 清单', 'return')
    assert '最佳多了 1,000 分' in final.text and '还没有新成绩' not in final.text
    keep = dict(final.controls)['没完成的留到下次']
    assert '已经清空' in _ask(w, ONE, keep, 'finish').text
    assert not sql(w, 'SELECT 1 FROM practice_checklist')
    assert not sql(w, 'SELECT 1 FROM practice_target')
    assert sql(w, 'SELECT slot,growth FROM weekly_reward_opportunity') == [(1, 8)]
    assert not w.path.exists()


def test_five_attempts_without_a_real_gain_do_not_resume_after_an_edit(world):  # noqa: F811
    w = _start(world, offer=True)
    for _ in range(5):
        publish(w, 1)
    settle(w)
    w.rows[0]['high_score'] = 899700
    publish(w)
    assert '推荐目标 · 适当' not in _ask(w, ONE, 'makina', 'edited').text
    assert '最近没有新的突破' in _ask(w, ONE, 'makina 适用目标', 'held').text
    assert not sql(w, "SELECT 1 FROM practice_event WHERE kind='growth-pb'")
    publish(w, 1, score=899800)
    assert '还差 200 分' in _ask(w, ONE, 'makina', 'resumed').text
    assert sql(w, "SELECT COUNT(*) FROM practice_event WHERE kind='growth-pb'") == [(1,)]
    assert not sql(w, "SELECT 1 FROM reward WHERE kind='GoalReward'")
