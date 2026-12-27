"""Pre-activation goals hand off only after independent attendance can take over."""
from datetime import datetime
import json
import unittest
from unittest.mock import patch

from experience import iso
from test_r2b_goals import score
import test_r2c_practice as practice
from taiko_bot.makina import progress_index
from taiko_bot.makina.release_calendar import ANCHOR, WEEK
from taiko_bot.makina.reward_weeks import SHANGHAI
from taiko_bot.makina.service import settle_for_sheet, sync_sheet_delivery
from taiko_bot.makina.wardrobe_catalog import THEMES
from taiko_bot.portfolio.batch import BatchStore

DAY = 86400
FIRST, SECOND, OTHER = (f'song:{i}:course:4' for i in (1, 2, 3))


def begin(c, now, songs=3):
    w = c.w
    w.now = now
    w.rows = [dict(song_no=i, level=4, stage_cnt=8, high_score=820000, best_score_rank=4,
                   clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0, crown='silver',
                   update_datetime=iso(now - 900)) for i in range(1, songs + 1)]
    w.publish(w.now - 10)
    return w


def deliver(w, *cards):
    w.fx.offer(list(cards))
    w.deliver()
    sync_sheet_delivery(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)


def stable(c):
    facts = c.sql('SELECT * FROM practice_event ORDER BY id')
    payments = c.sql('SELECT * FROM reward ORDER BY id')
    c.sync()
    c.ask()
    c.ask('makina')
    c.assertEqual(c.sql('SELECT * FROM practice_event ORDER BY id'), facts)
    c.assertEqual(c.sql('SELECT * FROM reward ORDER BY id'), payments)
    with c.w.engine.ledger.snapshot() as tx:
        c.assertTrue(progress_index.audit(tx, c.w.fx.player, c.w.engine.rules, deep=True))


def replay(c, mode, *, paid=False):
    # All three had a PB. Only the first and third were on the original
    # sheet. The first earns gold and is played again before the handoff.
    # With the official dates, the two preceding weeks straddle the original
    # goal table. Check both real histories without moving its 21 Dec start.
    opened = ANCHOR - WEEK if paid else ANCHOR - 2 * WEEK
    w = begin(c, ANCHOR - WEEK + (3600 if paid else -3600))
    deliver(w, score(1), score(3))
    c.sync()
    c.sync(1, 2, 3, high_score=954000, best_score_rank=5)
    if mode != 'batch':
        c.ask()
    c.sync(seconds=3600)
    if mode != 'batch':
        c.ask()
    prior = c.sql("SELECT * FROM reward WHERE week<? ORDER BY id", ANCHOR)
    frozen = c.sql("SELECT week,rules FROM cycle WHERE week<? ORDER BY week", ANCHOR)
    c.sync(1, 2, seconds=3600, high_score=964000)
    if mode == 'live':
        c.ask()
    w.now = ANCHOR + 20
    checked = set()
    examine = BatchStore.makina_action_statuses

    def tracked(store, grant, actions):
        items = tuple(actions)
        checked.update(item['actionId'] for item in items)
        return examine(store, grant, items)

    with patch.object(BatchStore, 'makina_action_statuses', tracked):
        if mode == 'new-target':
            deliver(w, dict(score(1, 980000), actionId='higher'))
        c.sync(seconds=600)
        c.sync(1, 2, seconds=600, high_score=974000)
        settle_for_sheet(w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now)
    if mode in ('gold', 'new-target'):
        c.assertNotIn('a3', checked)
    c.ask('makina 季度 序章')
    after = c.sql("SELECT chart,reward_week,spec FROM practice_event WHERE kind='play' ORDER BY reward_week,chart,id")
    c.assertEqual([(chart, week, (s.get('action') or {}).get('actionId'), s.get('origin'))
                   for chart, week, raw in after for s in [json.loads(raw)]],
                  sorted([(FIRST, opened, 'a1', None), (OTHER, opened, 'a3', None),
                          (FIRST, ANCHOR - WEEK, 'a1', None),
                          (FIRST, ANCHOR, 'higher', None) if mode == 'new-target' else (FIRST, ANCHOR, None, 'self'),
                          (SECOND, ANCHOR, None, 'self')], key=lambda row: (row[1], row[0])))
    c.assertEqual(c.count("kind='growth-pb'"), 5)
    c.assertEqual(c.sql('SELECT week,COUNT(slot),SUM(growth) FROM weekly_reward_opportunity GROUP BY week ORDER BY week'),
                  [(ANCHOR - WEEK, 2, 16), (ANCHOR, 2, 16)] if paid else
                  [(ANCHOR - 2 * WEEK, 2, 16), (ANCHOR - WEEK, 1, 8), (ANCHOR, 2, 16)])
    c.assertEqual(c.sql("SELECT week,SUM(exp),SUM(sand) FROM reward WHERE kind='GoalReward' GROUP BY week"),
                  [(ANCHOR - WEEK, 20, 20)] if paid else [])
    c.assertEqual(c.sql("SELECT week,SUM(exp),SUM(sand) FROM reward WHERE kind='WeeklyExtra' GROUP BY week ORDER BY week"),
                  [(ANCHOR - WEEK, 5, 5), (ANCHOR, 10, 10)] if paid else
                  [(ANCHOR - WEEK, 10, 10), (ANCHOR, 10, 10)])
    w.now += WEEK + 2 * DAY
    c.ask()
    c.assertEqual(c.sql('SELECT exp,sand,bond FROM profile'), [(35, 35, 2)] if paid else [(20, 20, 3)])
    c.assertTrue(set(prior) <= set(c.sql("SELECT * FROM reward WHERE week<?", ANCHOR)))
    rules = c.sql("SELECT week,rules FROM cycle ORDER BY week")
    c.assertTrue(set(frozen) <= set(rules))
    c.assertTrue(all(('weekly_bond' in json.loads(raw)) == (week >= ANCHOR) for week, raw in rules))
    stable(c)


def stamp(iso_day):
    return int(datetime.fromisoformat(iso_day).replace(tzinfo=SHANGHAI).timestamp())


def recovered_origin(c, partner, *, whole_year=False):
    """Two platforms acknowledge their first sheets in reverse order."""
    first = stamp('2027-03-05' if whole_year else '2028-02-29')
    due = stamp('2028-03-05' if whole_year else '2029-03-01')
    old = stamp('2029-03-05')
    w = begin(c, first + 19 * 3600, songs=4)
    issuer = w.fx.actor
    w.fx.offer([score(1)])
    w.deliver()
    # The second binding can see its own sheet, never its partner's missing ACK.
    w.fx.actor = partner
    w.now = stamp('2028-03-05 19:00')
    c.ask('makina')
    c.sync()
    deliver(w, score(2))
    c.sync(1, 2, 3, high_score=921000)
    c.ask()
    # This fourth song sits inside the original year, but outside the
    # corrected leap-year letter. Its PB must follow the play, not the page.
    w.now = old - DAY
    c.sync(4, high_score=968000)
    c.ask()
    w.now = old
    original = c.ask('makina 周年')
    c.assertIn('2028.03.05 至 2029.03.04', original)
    c.assertIn('968,000', original)
    key = "SELECT number,occurred_at,favorite_at,detail FROM personal_memory WHERE memory_key='year/1'"
    number, at, _, _ = c.sql(key)[0]
    c.assertEqual(at, old)
    c.ask(f'makina 收藏回忆 {number}')
    c.assertIn('2029.03.05', c.ask(f'makina 分享 回忆 {number}'))
    pointer = "kind='account' AND name='delivery'"
    prior = c.scalar('SELECT value FROM makina_progress WHERE ' + pointer)
    c.assertEqual(json.loads(prior)['delivery'], 2)
    frozen = c.sql('SELECT * FROM reward')
    w.now += 30
    w.fx.actor = issuer
    c.ask('makina 周年')
    # Delivery 1 was inserted after delivery 2. A target id or registration
    # timestamp would still keep the wrong day, or duplicate a whole year.
    epoch = stamp('2028-03-05')
    periods = [(first, due, old, 2)]
    if whole_year:
        periods.append((epoch, old, w.now, 1))
    archive = "SELECT kind,start_at,revision,payload FROM makina_review WHERE kind IN ('year','season') ORDER BY 1,2"
    corrected = c.sql(archive)
    letters = [json.loads(row[-1]) for row in corrected if row[0] == 'year']
    c.assertEqual([row['records'] for row in letters], [0, 4] if whole_year else [3])
    moments = letters[-1]['moments']
    c.assertEqual({r['chart'] for r in moments}, {FIRST, SECOND, OTHER} | (
        {'song:4:course:4'} if whole_year else set()))
    c.assertNotIn('968000', json.dumps(letters[0]))
    c.assertEqual(c.sql("SELECT start_at,end_at,created_at,revision FROM makina_review "
                        "WHERE kind='year' ORDER BY start_at"), periods)
    c.assertEqual(c.scalar('SELECT created_at FROM player'), epoch + 19 * 3600)
    saved, changed, favorite, detail = c.sql(key)[0]
    c.assertEqual((saved, changed, favorite), (number, due, old))
    c.assertEqual(json.loads(detail)['start_at'], first + 19 * 3600)
    for tag, when in [('met30', first + 30 * DAY), ('met100', first + 100 * DAY), ('year1', due)]:
        c.assertEqual(c.scalar('SELECT item_id FROM growth_memory WHERE kind=?', tag), f'day/{when}')
    c.assertTrue(set(frozen) <= set(c.sql('SELECT * FROM reward')))
    w.fx.actor = partner
    c.assertIn('重新预览', c.ask('makina 确认分享'))
    c.assertFalse(c.sql("SELECT 1 FROM growth_memory WHERE kind='share'"))
    c.assertIn('分享预览', c.ask(f'makina 分享 回忆 {number}'))
    c.assertIn('真希奈的纪念卡', c.ask('makina 确认分享'))
    c.assertEqual(c.sql("SELECT occurred_at FROM growth_memory WHERE kind='share'"), [(w.now,)])
    for viewer in (issuer, partner, issuer):
        w.fx.actor = viewer
        c.assertEqual('968,000' in c.ask('makina 周年'), whole_year)
        c.assertEqual(c.sql(archive), corrected)
    # A stale but internally consistent locator can hide delivery 1 even
    # though MAX(delivery) did not move. An explicit audit must catch it.
    args = w.fx.player, w.engine.rules
    payments = c.sql('SELECT * FROM reward ORDER BY id')
    with w.engine.ledger.transaction() as tx:
        c.assertTrue(progress_index.audit(tx, *args, deep=True))
        tx.execute('UPDATE makina_progress SET value=? WHERE ' + pointer, (prior,))
        c.assertFalse(progress_index.audit(tx, *args, deep=True))
        progress_index.update(tx, *args, rebuild=True)
        c.assertTrue(progress_index.audit(tx, *args, deep=True))
    c.assertEqual(json.loads(c.scalar('SELECT value FROM makina_progress WHERE ' + pointer))['delivery'], 1)
    c.assertEqual(c.sql('SELECT * FROM reward ORDER BY id'), payments)
    c.assertEqual(c.sql(archive), corrected)
    stable(c)
    c.assertEqual(c.sql("SELECT start_at,end_at,created_at,revision FROM makina_review "
                        "WHERE kind='year' ORDER BY start_at"), periods)


def revoked_moment(cases, partner, bind):
    """A same-clock correction retires a confirmed crown and PB for every reader."""
    from test_r2c_chapter_review import corrected

    c = corrected(cases, metadata=True)
    w, issuer = c.w, c.w.fx.actor
    bind(w, partner)
    with cases.interrupt(w):
        c.ask()
        w.now = ANCHOR + 366 * DAY
        for command in ('季度 1', '周年'):
            cases.assertIn('全连', c.ask('makina ' + command))
        frozen = cases.credited(c)
    c.sync()
    query = "SELECT kind,revision,payload FROM makina_review WHERE kind IN ('year','season') ORDER BY kind,start_at"
    for viewer in (issuer, partner, issuer):
        w.fx.actor = viewer
        for command in ('季度 1', '周年', '分享 季度 1', '分享 周年'):
            page = c.ask('makina ' + command)
            cases.assertNotIn('全连', page)
            cases.assertNotIn('880,000', page)
        letters = [(kind, revision, json.loads(raw)) for kind, revision, raw in c.sql(query)]
        amended = [(kind, data) for kind, revision, data in letters if revision == 2]
        cases.assertEqual([kind for kind, _ in amended], ['season', 'year'])
        for kind, data in amended:
            cases.assertEqual((data['records'], data['bests'], data['crowns']), (1, 0, []), kind)
            moment, = data['moments']
            cases.assertEqual((moment['kind'], moment['crown'], moment['pb_after']), ('practice', None, None))
    cases.repeat(c, frozen)


def recovered_pointer(c):
    """No first goal, a later valid sheet and an older writer unaware of the locator."""
    from taiko_bot.makina import chapter_evidence, first_delivery

    w = begin(c, ANCHOR + 300)
    c.ask('makina')
    c.sync(1, high_score=851000)
    c.ask()
    key = "kind='account' AND name='delivery'"
    initial = c.scalar('SELECT value FROM makina_progress WHERE ' + key)
    w.rows[0]['stage_cnt'] = None
    c.sync()
    deliver(w, score(1))
    c.ask()
    c.assertEqual(c.scalar('SELECT delivery FROM practice_delivery_sync'), 1)
    c.assertFalse(c.sql('SELECT * FROM practice_target_exposure'))
    w.rows[0]['stage_cnt'] = 9
    c.sync(seconds=DAY)
    deliver(w, score(2))
    sent = w.now
    # The prior binary can register this receipt without touching the
    # settlement cursor, leaving the previous signed empty pointer intact.
    c.assertEqual(c.scalar('SELECT delivery FROM practice_sync_cursor'), 1)
    args = w.fx.player, w.engine.rules
    facts = c.sql('SELECT * FROM practice_event ORDER BY id')
    rewards = c.sql('SELECT * FROM reward ORDER BY id')
    for fault in ('delivery-only', 'old', 'cursor', 'torn', 'missing', 'rebuild'):
        with w.engine.ledger.transaction() as tx:
            if fault in ('delivery-only', 'old', 'cursor'):
                tx.execute('UPDATE makina_progress SET value=? WHERE ' + key, (initial,))
                if fault == 'old':
                    tx.execute('UPDATE practice_sync_cursor SET version=?', (json.dumps(['durable-goals/3']),))
                elif fault == 'cursor':
                    tx.execute('DELETE FROM practice_sync_cursor')
            elif fault == 'torn':
                tx.execute("UPDATE makina_progress SET value='{}' WHERE " + key)
            else:
                tx.execute('DELETE FROM makina_progress WHERE ' + key)
            c.assertFalse(progress_index.audit(tx, *args, deep=True))
            if fault == 'rebuild':
                progress_index.update(tx, *args, rebuild=True)
            if fault in ('torn', 'missing'):
                c.assertEqual(chapter_evidence.first_sheet(tx, w.fx.player)['at'], sent)
        c.sync()
        day = datetime.fromtimestamp(sent, SHANGHAI).strftime('%Y.%m.%d')
        c.assertIn('第一份推荐 · ' + day, c.ask('makina 成长对照'))
        with w.engine.ledger.snapshot() as tx:
            c.assertEqual(first_delivery.read(tx, w.fx.player)['delivery'], 2)
            c.assertTrue(progress_index.audit(tx, *args, deep=True))
            c.assertEqual(chapter_evidence.first_sheet(tx, w.fx.player), dict(at=sent, goals=1, reached=0))
        c.assertEqual(c.sql('SELECT * FROM practice_event ORDER BY id'), facts)
        c.assertEqual(c.sql('SELECT * FROM reward ORDER BY id'), rewards)


def exchange_at_boundary(c):
    """A genuine, unspent balance and a quote spanning midnight."""
    w = begin(c, ANCHOR - 60, songs=12)
    c.assertIn('主题还没开始', c.ask('makina 商品 301'))
    w.now = ANCHOR
    c.assertIn('第 1 季', c.ask('makina 主题'))
    for week in range(4):
        c.sync(*range(1, 13), seconds=WEEK if week else 300)
        c.ask()
    c.assertEqual(c.scalar('SELECT sand FROM profile'), 355)
    w.now = THEMES[0].end - 1
    c.assertIn('请核对后再确认', c.ask('makina 商品 301'))
    c.assertIn('主题还没开始', c.ask('makina 试穿 311'))
    w.now += 1
    c.assertIn('兑换成功', c.ask('makina 兑换 301'))
    c.assertIn('已经换上', c.ask('makina 装备 301'))
    chapter = c.sql("SELECT * FROM makina_review WHERE kind='season' AND start_at=?", ANCHOR)
    c.assertEqual(len(chapter), 1)
    w.now = THEMES[-1].end + 1
    c.assertIn('档案商店常驻', c.ask('makina 主题 1'))
    c.assertIn('请核对后再确认', c.ask('makina 商品 345'))
    c.assertIn('兑换成功', c.ask('makina 兑换 345'))
    c.assertIn('没有重复扣款', c.ask('makina 兑换 301'))
    c.assertEqual(c.sql('SELECT item_id FROM equipped_item'), [('winter_palette',)])
    c.assertEqual(c.sql('SELECT item_id,price FROM purchase ORDER BY id'),
                  [('winter_palette', 180), ('star_title_stage', 100)])
    c.assertEqual(c.scalar('SELECT sand FROM profile'), 355)
    stable(c)
    c.assertEqual(c.sql("SELECT * FROM makina_review WHERE kind='season' AND start_at=?", ANCHOR), chapter)


class Cutover(unittest.TestCase):
    def room(self, source):
        c = practice.Practice()
        self.addCleanup(c.doCleanups)
        c.setup_world(source=source, rows=0, now=ANCHOR - 2 * WEEK)
        return c

    def test_early_play_handover_is_the_same_on_each_route(self):
        for source in ('wahlap', 'hiroba'):
            for mode in ('live', 'batch', 'gold', 'new-target'):
                for paid in (False, True):
                    with self.subTest(source=source, mode=mode, paid=paid):
                        replay(self.room(source), mode, paid=paid)

    def test_a_late_delivery_redates_existing_bookmarks_and_invalidates_old_previews(self):
        for whole_year in (False, True):
            with self.subTest(whole_year=whole_year):
                c = self.room('wahlap')
                partner = 'qq_official:cutover'
                c.w.fx.state.records.append((2, partner, c.w.fx.player, 1, 1, c.w.fx.source, 0))
                recovered_origin(c, partner, whole_year=whole_year)

    def test_first_and_final_theme_are_permanent(self):
        exchange_at_boundary(self.room('wahlap'))

    def test_older_progress_and_unusable_first_receipt(self):
        recovered_pointer(self.room('wahlap'))

    def test_retracted_milestones_never_return_on_the_other_platform(self):
        from test_r2c_equivalence import EqualEvidence

        def bind(w, actor):
            w.fx.state.records.append((2, actor, w.fx.player, 1, 1, w.fx.source, 0))

        cases = EqualEvidence()
        self.addCleanup(cases.doCleanups)
        revoked_moment(cases, 'qq_official:cutover', bind)
