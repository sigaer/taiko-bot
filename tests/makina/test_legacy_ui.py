"""Pure display/PNG regression; no QQ client, native player or live database."""
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
import unittest

from PIL import Image

from taiko_bot.makina.collection_catalog import BY_ID
from taiko_bot.makina.display_projection import project
from taiko_bot.makina.legacy_catalog import MILESTONES
from taiko_bot.makina.presentation import render
from taiko_bot.makina.presentation.image import available_font, render_text_image
from taiko_bot.makina.presentation.safety import UnsafeCopy
from taiko_bot.makina.qq import parse
from test_presentation import catalog, state


def legacy_state(values=(120, 90, 80, 50, 10), coverage='lower_bound', kind='makina_first_publication'):
    data = state()
    metrics = dict(zip(('charts', 'songs', 'clear', 'fc', 'df'), values))
    snapshot = dict(publication='private-publication', sequence=9, fingerprint='private-fingerprint',
                    source='wahlap', catalog_revision='private-catalog', lineage=('wahlap', 'private-player', ()),
                    observed_at=1796212800, metrics=metrics, coverage={key: coverage for key in metrics})
    data['legacy'] = dict(baseline_kind=kind, baseline_at=1796193055, baseline=deepcopy(snapshot),
                          latest=snapshot, comparable=True, adopted=False, new_milestones=0,
                          milestones=[dict(id=m.id, unlocked=(metrics[m.metric] or 0) >= m.threshold)
                                      for m in MILESTONES])
    return data


class LegacyPages(unittest.TestCase):
    def page(self, command, data):
        return render(project(parse('makina ' + command), data, catalog()))

    def test_routes_buttons_and_independent_journey(self):
        data = legacy_state()
        home = self.page('', data)
        self.assertIn(('太鼓履历', 'makina 履历'), home.controls)
        self.assertIn(('共同成长', 'makina 共同成长'), home.controls)
        for command in ('履历', '履历详情', '履历成就', '履历成就 2', '履历成就 999', '共同成长'):
            with self.subTest(command=command):
                result = self.page(command, data)
                self.assertIsNotNone(result.card)
                self.assertLessEqual(len(result.controls), 10)
                for _, payload in result.controls:
                    self.assertNotEqual(parse(payload).page_name, '用法')
                self.assertNotIn('private-', result.text)
        self.assertIn('共同成长成就 0 项', self.page('履历', data).text)
        self.assertIn('累计经验 0', self.page('共同成长', data).text)
        self.assertIn('本周成长 0/100', self.page('共同成长', data).text)

    def test_per_metric_coverage_never_makes_up_zero_or_remaining_distance(self):
        data = legacy_state((12, 10, 8, 1, None))
        data['legacy']['latest']['coverage']['df'] = 'unavailable'
        for page in range(1, (len(MILESTONES) + 4) // 5 + 1):
            text = self.page(f'履历成就 {page}', data).text
            self.assertNotIn('还差', text)
        overview = self.page('履历', data).text
        self.assertIn('至少 12 张', overview)
        self.assertIn('早期记录可能不全', overview)
        self.assertNotIn('已核实统计范围完整', overview)
        self.assertIn('暂时无法核实', overview)
        self.assertNotIn('0 张', overview)
        data['legacy']['latest']['coverage']['charts'] = 'complete'
        self.assertIn('还差 38 张', self.page('履历成就', data).text)
        data['legacy']['latest']['metrics']['df'] = 0
        data['legacy']['latest']['coverage']['df'] = 'complete'
        self.assertIn('全良收藏 · DF　0 张', self.page('履历', data).text)

    def test_origin_dates_baseline_and_coverage_change_are_explicit(self):
        for kind, expected in (
            ('first_makina_observation', '开始与真希奈同行时已拥有'),
            ('makina_first_publication', '开始与真希奈同行时已拥有'),
            ('r1_3_adoption', '从本次开始记录履历'),
        ):
            data = legacy_state(kind=kind)
            data['legacy']['comparable'] = False
            data['legacy']['baseline']['metrics']['charts'] = 20
            text = self.page('履历详情', data).text
            self.assertIn(expected, text)
            self.assertIn('起点 · 至少 20 张', text)
            self.assertIn('当前 · 至少 120 张', text)
            self.assertIn('不计算增长差额', text)
            self.assertIn('不是成绩取得时间', text)

    def test_awards_remain_visible_after_current_count_falls(self):
        data = legacy_state()
        data['legacy']['latest']['metrics'] = {key: None for key in data['legacy']['latest']['metrics']}
        data['legacy']['latest']['coverage'] = {key: 'unavailable' for key in data['legacy']['latest']['coverage']}
        text = self.page('履历成就', data).text
        self.assertIn('已达成 · 永久保留', text)
        self.assertIn('曲库藏家', text)
        self.assertNotIn('还差', text)

    def test_title_source_and_single_inheritance_announcement(self):
        data = legacy_state()
        title = BY_ID['legacy_library_collector']
        data['inventory'] = {title.id: 1796193055}
        data['legacy'].update(adopted=True, new_milestones=10)
        result = self.page('背包', data)
        self.assertIn('履历里程碑', result.text)
        self.assertIn('称号收录于', result.text)
        self.assertEqual(result.caption, '')
        self.assertIn('整理好了此前的收藏履历', ''.join(result.notices))
        self.assertIn(('装备曲库藏家', f'makina 装备 {title.number}'), result.controls)
        data['legacy'].update(adopted=False, new_milestones=0)
        self.assertNotIn('整理好了', self.page('背包', data).caption)

    def test_empty_metadata_and_untrusted_names_are_never_forwarded(self):
        data = legacy_state()
        data['legacy']['baseline_at'] = 10**100
        data['legacy']['latest']['source'] = 'source_account private-player'
        data['legacy']['milestones'][0].update(name='private-name', threshold='fingerprint', value='sequence')
        original = deepcopy(data)
        text = self.page('履历', data).text
        self.assertNotIn('private-', text)
        self.assertIn('时间暂时无法核实', text)
        self.assertEqual(data, original)
        for command in ('履历', '履历详情'):  # nothing read yet: one plain card, no row of disclaimers
            text = self.page(command, state()).text
            self.assertIn('还没有读到你的成绩。', text)
            self.assertIn('taikoupdate', text)
            self.assertNotIn('暂时无法核实', text)
        data['legacy']['latest']['metrics']['charts'] = True
        self.assertIn('暂时无法核实', self.page('履历', data).text)

    def test_png_pages_and_new_internal_field_guards(self):
        font = available_font('/home/sigaer/taiko')
        data = legacy_state()
        for command in ('履历', '履历详情', '履历成就', '履历成就 999', '共同成长'):
            result = self.page(command, data)
            with Image.open(render_text_image(result, font)) as png:
                png.verify()
                self.assertEqual(png.width, 1040)
                self.assertLess(png.height, 4000)
        reply = self.page('履历', data)
        for private in ('legacy_profile', 'legacy_milestone', 'coverage', 'lower_bound', 'sequence', 'source_account'):
            with self.assertRaises(UnsafeCopy):
                render_text_image(replace(reply, card=replace(reply.card, subtitle=private)), font)
