"""The voice book: every line honest, complete and not repeating itself."""
from datetime import datetime, timedelta
from string import Formatter
import unittest

from scripts.makina import voice_report
from taiko_bot.makina import voice
from taiko_bot.makina.presentation.safety import check_visible
from taiko_bot.makina.reward_weeks import SHANGHAI
from taiko_bot.makina.story_book import STORIES
from taiko_bot.makina.voice_book.almanac import FIXED, LUNAR

NOW = voice_report.START
PLAIN = ('ordinary', 'chat', 'rest', 'empty_memory', 'time_morning', 'time_noon', 'time_evening', 'time_night',
         'spring', 'summer', 'autumn', 'winter', 'before_session', 'memory_card', 'week_letter_open',
         'week_letter_close', 'month_open', 'month_close', 'checklist_empty', 'season_open', 'season_close',
         'anniversary_letter', 'compare', 'shop_browse', 'shop_bought', 'equipped', 'nickname_off')
NEEDS = {'hello': {}, 'legacy': dict(charts=9), 'return': dict(days=40), 'warm': dict(target=True), 'pb': dict(delta='5,000'),
         'tiny_pb': dict(delta='100'), 'big_pb': dict(delta='50,000'), 'crown': dict(combo=True), 'clear': dict(clear=True),
         'perfect': dict(perfect=True), 'gold': dict(gold=True), 'goal': dict(goal=True), 'debut': dict(debut=True),
         'long': dict(days=38), 'practice': dict(play=True), 'not_yet': dict(play=True, target=True),
         'near': dict(gap='900', line='普通目标'), 'attempts': dict(before='4,400', gap='1,200'), 'full': dict(full=True),
         'trio': dict(trio=True), 'levels': dict(levels=True), 'last_gold': dict(two_golds=True), 'last_level': dict(missing='挑战'),
         'level_up': dict(level=7), 'anniversary': dict(years=1), 'recall': dict(memory=True), 'festival': dict(festival='元旦'),
         'checklist_done': dict(done=2)}


def at(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=SHANGHAI).timestamp())


class VoiceTests(unittest.TestCase):
    def test_every_scene_answers_at_every_stage(self):
        for bond in range(1, 11):
            for scene, facts in {**dict.fromkeys(PLAIN, {}), **NEEDS}.items():
                line = voice.choose(scene, facts, bond, NOW, ())
                self.assertEqual(line.scene, scene, bond)
                self.assertTrue(line.render(facts))
            if bond >= 2:
                line = voice.choose('bond', dict(level=bond), bond, NOW, ())
                self.assertEqual((line.scene, line.minimum), ('bond', bond))
            if bond >= 3:
                self.assertEqual(voice.choose('nickname', dict(name='小夏'), bond, NOW, ()).scene, 'nickname')
                self.assertEqual(voice.choose('habit', dict(charts=4), bond, NOW, ()).scene, 'habit')

    def test_each_stage_adds_its_own_plain_words(self):
        plain = [line for scene in ('ordinary', 'chat', 'rest') for line in voice.SCENES[scene] if not line.required]
        for bond in range(1, 11):
            self.assertTrue([line for line in plain if line.minimum == bond], bond)

    def test_a_missing_empty_zero_or_unspeakable_fact_never_reaches_the_player(self):
        for line in voice.BOOK:
            for field in line.required:
                for missing in (None, '', False, 0, {'clear': 2}, ['x']):
                    facts = dict(dict.fromkeys(line.required, 100), **{field: missing})
                    self.assertEqual(line.say(facts), line.fallback, line.id)
            for _, name, *_ in Formatter().parse(line.text):
                self.assertTrue(name is None or name in (*line.required, *line.optional), line.id)
            check_visible(line.text + line.fallback)
            self.assertLessEqual(len(line.text), 42, line.id)

    def test_a_long_or_odd_song_name_moves_to_another_line(self):
        long = '很长很长的曲名' * 8
        for scene in ('recall', 'before_session', 'week_letter_open', 'memory_card'):
            facts = dict(NEEDS.get(scene, {}), title=long)
            for seed in range(12):
                line = voice.choose(scene, facts, 6, NOW + seed * voice.DAY, (('x', NOW),))
                self.assertEqual(line.scene, scene)
                self.assertNotIn(long, line.say(facts))
        odd = '{0} {title} 100%'
        said = [line.say(dict(memory=True, title=odd)) for line in voice.options('recall', dict(memory=True, title=odd), 6)]
        self.assertTrue(any(odd in text for text in said))

    def test_a_decisive_situation_silences_lines_that_ignore_it(self):
        self.assertTrue(all('quiet' in line.required for line in voice.options('week_letter_open', dict(quiet=True), 9)))
        self.assertTrue(all('day' in line.required for line in voice.options(
            'memory_card', dict(day=True, together_days=30, delta='100'), 10)))
        self.assertTrue(all('全部' not in line.text and '整张' not in line.text
                            for line in voice.options('checklist_done', dict(done=1), 10)))

    def test_the_first_time_in_a_scene_is_the_opener_then_the_scene_goes_round(self):
        shown = (('r20.ordinary.slow', NOW - voice.DAY),)
        self.assertEqual(voice.choose('last_gold', dict(two_golds=True), 8, NOW, shown).id, 'r20.last_gold.new')
        self.assertEqual(voice.choose('memory_card', dict(first=True), 1, NOW, shown).id, 'r22.memory_card.page_one')
        said = set()
        for step in range(len(voice.options('tiny_pb', dict(delta='100'), 10))):
            line = voice.choose('tiny_pb', dict(delta='100'), 10, NOW + step * 40 * voice.DAY, shown)
            shown = ((line.id, NOW + step * 40 * voice.DAY), *shown)
            said.add(line.id)
        self.assertEqual(len(said), len(voice.options('tiny_pb', dict(delta='100'), 10)))

    def test_small_and_large_improvements(self):
        for before, delta, scene in ((898_800, 100, 'tiny_pb'), (898_800, 1_200, 'tiny_pb'), (898_800, 9_900, 'pb'),
                                     (900_000, 40_000, 'big_pb'), (500_000, 30_000, 'pb'), (960_000, 10_000, 'big_pb'),
                                     (985_000, 1_600, 'pb'), (996_000, 3_000, 'pb'), (0, 400_000, 'pb')):
            self.assertEqual(voice.pb_scene(before, delta), scene, (before, delta))

    def test_calendar(self):
        self.assertEqual(voice.festival(at('2027-02-05T23:59')).get('festival'), '除夕')
        self.assertEqual(voice.festival(at('2027-02-06T00:00')), {'festival': '春节', 'spring_festival': True})
        self.assertEqual(voice.festival(at('2028-10-03T12:00')).get('festival'), '中秋节')
        self.assertEqual(voice.festival(at('2030-02-03T12:00')), {})
        self.assertEqual(voice.festival(at('2030-01-01T12:00')).get('festival'), '元旦')
        self.assertEqual(len(LUNAR), 18)
        for name, key in {*FIXED.values(), *LUNAR.values()}:
            self.assertTrue([line for line in voice.SCENES['festival'] if key in line.required], name)
        for new_year in ('2027-02-06', '2028-01-26', '2029-02-13'):
            day = datetime.fromisoformat(new_year)
            self.assertEqual(LUNAR[(day - timedelta(days=1)).date().isoformat()][1], 'eve')
            self.assertEqual(LUNAR[(day + timedelta(days=14)).date().isoformat()][1], 'lantern')
        for clock, scene in (('04:59', 'time_night'), ('05:00', 'time_morning'), ('11:00', 'time_noon'), ('15:00', ''),
                             ('17:00', 'time_evening'), ('22:00', 'time_night')):
            self.assertEqual(voice.time_scene(at(f'2027-03-01T{clock}')), scene)
        self.assertEqual([voice.season_scene(at(f'2027-{m:02}-10T12:00')) for m in (2, 3, 8, 11, 12)],
                         ['winter', 'spring', 'summer', 'autumn', 'winter'])

    def test_a_year_of_visits_does_not_loop(self):
        for name, pattern in voice_report.PATTERNS.items():
            for bond in (1, 10):
                rows = voice_report.simulate(bond, pattern)
                summary = voice_report._summary(rows)
                self.assertEqual((summary['twice'], summary['alike']), (0, 0), name)
                self.assertTrue(not summary['least'] or summary['least'] >= 10, (name, bond, summary))
                if bond == 10:
                    self.assertTrue(20 <= summary['own'] <= 70, (name, summary))

    def test_the_same_input_gives_the_same_line(self):
        shown = (('r20.ordinary.first', NOW - 90), ('retired.id', NOW - 95))
        self.assertEqual(voice.choose('ordinary', {}, 6, NOW, shown), voice.choose('ordinary', {}, 6, NOW, shown))
        self.assertNotEqual(voice.choose('ordinary', {}, 6, NOW, shown).id, 'r20.ordinary.first')

    def test_greetings_for_a_new_and_a_returning_player(self):
        first = {voice.choose('hello', {}, 1, NOW + day * voice.DAY, ()).id for day in range(60)}
        self.assertGreaterEqual(len(first), 6)
        self.assertTrue(all('我是真希奈' in line.text for line in voice.SCENES['hello']))
        for line in voice.SCENES['return']:
            self.assertNotRegex(line.text, '好久|隔了|天没|\\{days\\}|这么久|终于', line.id)

    def test_plain_words_instead_of_checking_jargon(self):
        for text in [line.text for line in voice.BOOK] + [p for story in STORIES.values() for p in story.paragraphs]:
            self.assertNotRegex(text, '核实|证据|回执|来源|补记|了不起')

    def test_no_pair_reads_like_a_synonym_swap(self):
        pairs = [(round(score, 2), a.text, b.text) for score, why, a, b in voice_report.duplicates() if score >= .6 and why == 'words']
        self.assertEqual(pairs, [])

    def test_tone_never_counts_absence_or_effort(self):
        texts = [line.text for line in voice.BOOK] + [p for story in STORIES.values() for p in story.paragraphs]
        for text in texts:
            for word in ('加油', '坚持', '努力', '每天都要', '为什么不来', '好想你', '想你了', '等你好久', '一直在等你', '失败', '辜负', '签到'):
                self.assertNotIn(word, text)

    def test_stories(self):
        wanted = {*(f'bond/{n}' for n in range(1, 11)), *(f'level/{n}' for n in (2, 10, 15, 20, 25, 30)),
                  'letter/first_week', 'letter/return', 'letter/season', 'letter/anniversary'}
        self.assertLessEqual(wanted, set(STORIES))
        self.assertTrue(20 <= len(STORIES) <= 40)
        self.assertEqual(len({story.title for story in STORIES.values()}), len(STORIES))
        for key, story in STORIES.items():
            self.assertEqual(key, story.id)
            self.assertTrue(4 <= len(story.paragraphs) <= 6, key)
            for text in (story.title, *story.paragraphs):
                check_visible(text)
                self.assertNotRegex(text, r'[{}]')
                self.assertLessEqual(len(text), 90)


if __name__ == '__main__':
    unittest.main()
