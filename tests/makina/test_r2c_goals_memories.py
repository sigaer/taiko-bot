"""A later personal best cannot retroactively become the score of an earlier FC."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import test_r2b_memories as fixture
from taiko_bot.makina import keepsakes


class MergedGoal(fixture.Keepsakes):
    def combo(self, *, delta=1):
        self.world()
        self.play(821000, song=10)
        self.play(905000, full_combo_cnt=1, clear_cnt=2, crown='gold', best_score_rank=5, delta=delta)
        return self.only('combo')

    def test_score_title_needs_one_dated_practice(self):
        combo = self.combo()
        self.assertIn('905,000 分的全连', keepsakes._titles(combo))
        older = replace(combo, detail=dict(combo.detail, keys=[]))
        two = replace(combo, detail=dict(combo.detail, keys=[*combo.detail['keys'], 'practice/earlier']))
        for item in (older, two):
            self.assertNotIn('分的全连', ' '.join(keepsakes._titles(item)))
            self.assertNotIn('全连，还多了', ' '.join(keepsakes._titles(item)))

    def test_two_plays_in_one_publication_prove_a_crown_and_a_best_separately(self):
        combo = self.combo(delta=2)
        self.assertIsNone(combo.occurred_at)
        self.assertNotIn('分的全连', ' '.join(keepsakes._titles(combo)))
        result = keepsakes.card(combo, {}).result
        self.assertIn('全连皇冠', result)
        self.assertIn('个人最佳 905,000 分', result)

    def test_later_gold_cannot_backdate_the_score_or_overwrite_the_first_month(self):
        combo = self.combo()
        self.play(945000, at=fixture.stamp('2027-01-02T10:00:00'), clear_cnt=3)
        revised = self.cards()[combo.number]
        self.assertEqual(revised.occurred_at, combo.occurred_at)
        self.assertEqual(revised.detail['gold_at'], self.w.now - 20)
        self.assertNotIn('分的全连', ' '.join(keepsakes._titles(revised)))
        self.assertNotIn('全连，还多了', ' '.join(keepsakes._titles(revised)))
        card = keepsakes.card(revised, {})
        self.assertIn('这页记下的个人最佳 945,000 分', card.notes)
        self.assertNotIn('945,000', card.change)
        self.assertIn('全连皇冠', card.change)
        self.assertIn('达成', card.result)
        self.assertNotIn('金合格', card.result)
        self.assertNotIn('945,000', card.result)
        self.assertIn('后来升为金合格 · 2027.01.02', card.notes)
        month = self.reply('makina 月报').text
        self.assertIn('905,000', month)
        self.assertIn('金合格 0 个', month)
        self.assertNotIn('945,000', month)
        self.assertNotIn('后来升为', month)
        for command in (f'makina 回忆卡 {combo.number}', f'makina 分享 回忆 {combo.number}', 'makina 确认分享'):
            reply = self.reply(command)
            for text in (reply.text, self.draw(reply, 'merged-' + command.split()[1])):
                self.assertNotIn('945,000 分的全连', text)
                self.assertIn('这页记下的个人最佳 945,000 分', text)
                self.assertLess(text.index('目标「900,000 分」达成'), text.index('这页记下的个人最佳'))
                self.assertIn('后来升为金合格 · 2027.01.02', text)

    def test_merged_progress_quotes_no_longer_offer_the_former_gap(self):
        data = dict(tags=['approach', 'goal'], gap=900, steps=3)
        self.assertIsNone(keepsakes._voice_facts('goal', data)['gap'])
        data['tags'] = ['approach']
        self.assertEqual(keepsakes._voice_facts('approach', data)['gap'], '900')

    def test_replaying_a_pass_behind_an_imported_upgrade_preserves_both_dates_and_the_higher_best(self):
        combo = self.combo()
        later = combo.occurred_at + 2 * fixture.DAY
        upgrade = replace(combo, kind='gold', sort_at=later, occurred_at=later, interval_end=later,
                          detail=dict(combo.detail, tags=['gold', 'pb'], keys=['practice/later'], after=945000))
        initial = SimpleNamespace(goal=True, gold=False, occurred_at=combo.occurred_at,
                                  interval_start=combo.interval_start, interval_end=combo.interval_end,
                                  observed_at=combo.recorded_at)
        album = Mock()
        for _ in range(2):
            keepsakes._merge(album, upgrade, initial, combo.kind, combo.detail)
            _, kind, clock, merged, sort_at = album.update.call_args.args
            self.assertEqual((clock[0], sort_at), (combo.occurred_at, combo.sort_at))
            self.assertEqual((merged['gold_at'], merged['after']), (later, 945000))
            upgrade = replace(combo, kind=kind, detail=merged)
            self.assertNotIn('945,000 分的全连', ' '.join(keepsakes._titles(upgrade)))
