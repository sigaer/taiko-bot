import unittest
from datetime import datetime, timezone
from taiko_bot.portfolio.cn_shelf import reconciled_stars
from taiko_bot.portfolio.r3_facts import project, record


class SourceFacts(unittest.TestCase):
    def test_legacy_hiroba_defaults(self):
        fields = dict(best_score_rank=0, stage_cnt=0, clear_cnt=0, full_combo_cnt=0,
                      dondaful_combo_cnt=0, update_datetime='2025-01-03')
        self.assertEqual(record(fields, 'hiroba'), {})
        fields.update(_hiroba_badge='silver', best_score_rank=4, _hiroba_crown='silver', clear_cnt=1)
        observed = record(fields, 'hiroba')
        self.assertEqual((observed['best_score_rank'], observed['clear_cnt'], observed['full_combo_cnt']), (4,1,0))
        self.assertNotIn('update_datetime', observed)

    def test_lineage_and_empty(self):
        t = datetime.now(timezone.utc)
        self.assertEqual(project({'songs':[]}, 'p', t)[0], {})
        for current in ({}, {'songs':None}, {'songs':[], '_meta':{'source_account':'q'}},
                        {'songs':[], '_meta':{'merge_topology':['p','q']}}):
            with self.assertRaises(ValueError):
                project(current,'p',t)

    def test_virtual_profile_can_plan_but_keeps_no_source_clock(self):
        t = datetime.now(timezone.utc)
        player = 'u0_onebot_v11_9'
        meta = {'source': 'merged-bind', 'full': True, 'merge_topology': ['123456', '000012345678']}
        row = dict(song_no=3, level=4, stage_cnt=4, clear_cnt=3, high_score=910000,
                   update_datetime='2025-01-01', highscore_datetime='2024-12-01')
        payload = dict(songs=[row], _meta=meta)
        item = project(payload, player, t)[0]['song:3:course:4']
        self.assertEqual((item['high_score'], item['stage_cnt'], item['clear_cnt']), (910000, 4, 3))
        self.assertNotIn('update_datetime', item)
        self.assertNotIn('highscore_datetime', item)
        with self.assertRaises(ValueError):
            project(payload, '123456', t)
        for changed in (dict(source='wahlap'), dict(full=False), dict(mergeTopology=['123']),
                        dict(merge_topology=['7', '7']), dict(merge_topology=['12', 'u0_a'])):
            with self.assertRaises(ValueError):
                project(dict(payload, _meta=dict(meta, **changed)), player, t)

    def test_conflicts_and_future(self):
        t = datetime.fromisoformat('2026-12-06T12:00:00+00:00')
        r = dict(song_no=1, level=4, high_score='800000')
        for other in (dict(r, high_score=799900), dict(r, song_id=2),dict(r, update_datetime='2027-01-01')):
            rows, bad, _ = project({'songs':[r,other]},'p',t)
            self.assertFalse(rows)
            self.assertEqual(bad, {'song:1:course:4'})

    def test_manual_and_native_counters(self):
        row=dict(high_score='779000',best_score_rank=None,clear_cnt='0',full_combo_cnt=0,dondaful_combo_cnt=0)
        self.assertNotIn('clear_cnt',record(row,'manual'))
        self.assertEqual(record(row,'wahlap')['clear_cnt'],0)
        self.assertNotIn('best_score_rank',record(row,'wahlap'))

    def test_contradictory_row_has_no_achievement_fact(self):
        row = dict(song_no=1, level=3, high_score=800000, stage_cnt=0)
        self.assertNotIn('high_score', record(row, 'wahlap'))
        current = dict(songs=[row], _meta={'source':'wahlap'})
        rows, bad, _ = project(current, 'p', datetime.now(timezone.utc))
        self.assertFalse(rows)
        self.assertEqual(bad, {'song:1:course:3'})

    def test_catalog_courses(self):
        raw = [dict(id=2, shelf_status=0, level_1=1, level_2=3,level_5=10)]
        merged = [dict(raw[0],arcade_availability={'cn':{'status':'available','levels':{'1':1,'2':4}}})]
        self.assertEqual(reconciled_stars(merged,raw), {'song:2:course:1':1})
        merged[0]['song_name']='双打'
        self.assertFalse(reconciled_stars(merged,raw))
