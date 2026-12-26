"""A review cohort uses only the purchases actually worn and practice facts known by cutoff."""
from contextlib import contextmanager
import sqlite3
import unittest
from unittest.mock import patch

from experience_wardrobe import savings_more
from test_r2b_goals import score
import test_r2_metrics as metrics
import test_r2c_final_parity as parity
from scripts.makina.visit_metrics import DAY, Sample, Visit, Window, report
from scripts.makina.visit_metrics_qa import read_qa
from taiko_bot.makina import collection
from taiko_bot.makina import wardrobe_catalog as shelf
from taiko_bot.makina.release_calendar import ANCHOR, WEEK


class Followup(unittest.TestCase):
    def shopper(self):
        self.reader = metrics.RealLedger()
        self.addCleanup(self.reader.doCleanups)
        self.w = self.reader.world()
        self.w.now = ANCHOR + DAY
        self.reader.request('商店', 'start')
        savings_more(self.w, 16000)

    def buy(self, number):
        for verb in ('商品', '兑换'):
            self.reader.request(f'{verb} {number}', f'{verb}-{number}')
        with sqlite3.connect(self.w.path) as conn:
            self.assertGreater(conn.execute('SELECT count(*) FROM purchase WHERE purchased_at=?',
                                            (self.w.now,)).fetchone()[0], 0)
        self.w.now += 1

    def hits(self, start=ANCHOR):
        data = self.reader.measure(week=start, since=ANCHOR, until=start + 4 * WEEK)
        metric = data['metrics']['equipped_14d']
        self.assertEqual(metric['eligible'], 1)
        return metric['hits']

    def test_pieces_bought_separately_acknowledged_as_worn_together(self):
        self.shopper()
        for part in shelf.THEMES[0].parts:
            self.buy(part.number)
        self.reader.request('装备 300', 'no-ack', ack=False)
        self.assertEqual(self.hits(), 0)
        self.reader.request('装备 300', 'ack')
        self.assertEqual(self.hits(), 1)
        self.reader.request('卸下 全部', 'off')
        self.assertEqual(self.hits(), 1)

    def test_wearing_a_set_after_only_buying_titles_does_not_equip_them(self):
        self.shopper()
        for number in (301, 302, 303, 304):
            self.buy(number)
        self.w.now += WEEK
        self.buy(300)
        self.reader.request('装备 300', 'no-title')
        self.assertEqual(self.hits(), 1)
        self.assertEqual(self.hits(ANCHOR + WEEK), 0)
        # A round-two receipt carried just the set id, even if only its titles were bought.
        with sqlite3.connect(self.w.path) as conn:
            conn.execute("INSERT INTO makina_visit(player,request_key,delivered_at,page,subject) "
                         "VALUES(?,'old-set',?,'装备','theme_1')", (self.w.fx.player, self.w.now))
        self.assertEqual(self.hits(ANCHOR + WEEK), 0)
        self.reader.request('装备 305', 'title')
        self.assertEqual(self.hits(ANCHOR + WEEK), 1)

    def test_same_second_top_up_does_not_change_a_partial_wear(self):
        self.shopper()
        self.buy(301)
        self.w.now += WEEK
        ledger = self.w.engine.ledger
        transaction = ledger.transaction
        topped_up = False

        @contextmanager
        def interleave(**options):
            nonlocal topped_up
            with transaction(**options) as tx:
                yield tx
                wearing = tx.execute('SELECT 1 FROM equipped_item').fetchone()
            if wearing and not topped_up:
                # A separate request buys the rest after commit, before the equipment snapshot.
                with transaction() as tx:
                    for verb, expected in (('quote', 'confirm'), ('purchase', 'purchased')):
                        actual = collection.act(tx, self.w.fx.player, verb, 300, self.w.now)
                        self.assertEqual(actual, expected)
                topped_up = True

        with patch.object(ledger, 'transaction', interleave):
            self.reader.request('装备 300', 'partial')
        self.assertTrue(topped_up)
        self.assertEqual(self.hits(), 1)
        self.assertEqual(self.hits(ANCHOR + WEEK), 0)
        self.reader.request('装备 300', 'complete')
        self.assertEqual(self.hits(ANCHOR + WEEK), 1)

    def test_an_unowned_set_or_title_alone_cannot_create_a_wear(self):
        self.shopper()
        self.reader.request('装备 300', 'missing')
        self.buy(305)
        self.reader.request('装备 300', 'only-title')
        self.assertEqual(self.hits(), 0)

    def test_autonomous_practice_page_is_a_followup(self):
        views = (Visit('p', ANCHOR + 2, 1, '自主练习'),)
        sample = Sample(views, (), (('p', ANCHOR + 1),), (), {}, {})
        data = report(sample, Window(ANCHOR, ANCHOR, ANCHOR + 3 * WEEK))
        self.assertEqual(data['metrics']['practice_return_7d']['hits'], 1)

    def test_retired_attempt_drops_out_only_once_the_correction_is_known(self):
        c, w = parity.FinalParity.opened(self)
        w.fx.offer([score(1), score(2)])
        w.deliver()
        c.ask()
        c.sync(1, stage_cnt=12)
        c.sync(1, stage_cnt=9, high_score=961000, seconds=WEEK, best_score_rank=7)
        with parity.interrupted_history(w):
            c.ask()
        cutoff = w.now + 1

        def exact(until):
            sample = read_qa(w.fx.root, Window(ANCHOR + WEEK, ANCHOR, until))
            return sample['coverage']['exact_play_accounts']

        self.assertEqual(exact(cutoff), 1)
        w.now = cutoff
        c.ask()
        self.assertEqual(exact(cutoff), 1)
        self.assertEqual(exact(cutoff + 1), 0)
