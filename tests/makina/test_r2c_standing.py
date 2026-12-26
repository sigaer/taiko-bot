"""A verified goal on an edited score and the play that it did not describe."""
from contextlib import nullcontext
from itertools import product
import json
import unittest

import test_r2c_equivalence as examples
from taiko_bot.makina import practice_revision, shared_experience
from taiko_bot.makina.release_calendar import ANCHOR


def corrected(x, source, mode, before, restore, tail):
    c = x.opened(source, (examples.crown if mode == 'crown' else examples.score)(1))
    w, ordinary = c.w, mode == 'ordinary'
    best = 910000 if ordinary else 860000 if mode == 'pb' and not before else None
    if not before:
        c.sync(1, high_score=best or 820000, best_score_rank=5 if ordinary else 4)
    w.rows[0].update(high_score=955000, best_score_rank=7, full_combo_cnt=1, crown='gold')
    c.sync()  # Score correction only. The play counter hasn't changed.
    if before:
        c.sync(1)
    if tail:
        c.sync()
    with x.interrupt(w) if restore else nullcontext():
        c.ask()
        c.ask('makina 收藏回忆 1')
        favorite = c.scalar('SELECT favorite_at FROM personal_memory WHERE number=1')
        paid = x.credited(c)
    c.sync()
    c.ask()
    x.assertEqual(x.facts(c), [(examples.CHART, 'goal', ANCHOR if ordinary else None, not ordinary)])
    x.assertIsNotNone(favorite)
    x.assertEqual(c.scalar('SELECT favorite_at FROM personal_memory WHERE number=1'), favorite)
    x.assertEqual(c.count("kind='play' AND " + practice_revision.current('practice_event')), 1)
    x.assertEqual(c.count("kind='growth-crown' AND " + practice_revision.current('practice_event')), 0)
    x.assertEqual(c.count("kind='growth-pb' AND " + practice_revision.current('practice_event')), int(bool(best)))
    page = c.experiences()
    item, = page
    x.assertEqual((item.standing_only, item.crown, item.pb_after), (not ordinary, None, best))
    x.assertEqual((item.play_week, item.gold_week), (ANCHOR, None))
    with w.fx.reader.grant(w.fx.actor) as grant, w.engine.ledger.snapshot() as db:
        x.assertEqual(shared_experience.recent(db, grant, w.now, limit=1), page)
        x.assertFalse(shared_experience.recent(db, grant, w.now, limit=1, before=item.cursor))
    detail = json.loads(c.scalar('SELECT detail FROM personal_memory'))
    x.assertEqual((detail.get('after'), detail.get('crown')), (best, None))
    x.assertTrue({'first_goal', 'first_practice'} <= set(detail['tags']))
    x.assertEqual('first_gold' in detail['tags'], not ordinary)
    x.assertFalse({'combo', 'perfect'} & set(detail['tags']))
    card = c.ask('makina 回忆卡 1')
    history = c.ask('makina 共同经历')
    for message in (history, card):
        x.assertEqual('另据成绩' in message, not ordinary)
        x.assertNotIn('获得全连', message)
        x.assertNotIn('955,000', message)
        if best:
            x.assertIn(f'{best:,} 分', message)
    if not ordinary:
        x.assertIn('未归入特定奖励周', history)
        x.assertIn('日期未确定', card)
    counts = x.repeat(c, paid)
    x.assertEqual((counts.get('fc', 0), counts.get('gold_pass', 0)), (0, int(not ordinary)))


class CorrectedStanding(unittest.TestCase):
    def test_verified_numbers_are_not_claims_about_the_same_play(self):
        for source, mode, before, restore, tail in product(
                ('wahlap', 'hiroba'), ('pb', 'crown', 'ordinary'), (False, True), (False, True), (False, True)):
            if mode == 'ordinary' and before:
                continue  # Already above the line, a later no-change play cannot cross the ordinary line.
            with self.subTest(source=source, mode=mode, before=before, restore=restore, tail=tail):
                x = examples.EqualEvidence()
                try:
                    corrected(x, source, mode, before, restore, tail)
                finally:
                    x.doCleanups()
