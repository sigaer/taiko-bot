"""Actual Center parser, score save, private receipt and immutable score read."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from taiko_bot.runtime.player.center.hiroba.normalize import score_detail_to_userdata_record
from taiko_bot.runtime.player.center.hiroba.observation import after_commit, parse_observed_detail
from taiko_bot.makina.hiroba_receipts import read_proofs, write_proofs
from taiko_bot.portfolio.outcomes import CUMULATIVE
from taiko_store.publication import PublicationStore

START = '2026-12-01T10:01:00+08:00'
STATUS = ('<div class="scoreDetailStatus"><img class="crown" src="image/sp/640/crown_large_2_640.png">'
          '<img class="best_score_icon" src="image/sp/640/best_score_rank_5_640.png"></div>')


def node(field, text):
    return f'<div class="{field}"><span>{text}</span></div>'


def html():
    return STATUS + ''.join(node(k, v) for k, v in [('stage_cnt', '8回'), ('high_score', '900,000点'),
            ('clear_cnt', '5回'), ('full_combo_cnt', '0回'), ('dondaful_combo_cnt', '0回')])


class AcquisitionObservation(unittest.TestCase):
    def test_counter_units_and_unambiguous_nodes(self):
        for explicit in (html(), html().replace('回', '').replace('点', ''), html().replace('.png', '.png?v=2'),
                         html().replace('8回', '8</span><span>回').replace('900,000', '900</span>,<span>000'),
                         html().replace('dondaful_combo_cnt', 'dondafull_combo_cnt')):
            detail, observed = parse_observed_detail(explicit, '9', 4, START)
            self.assertEqual((detail.stage_cnt, detail.score), (8, 900000))
            self.assertEqual(set(observed['required_counters']), set(CUMULATIVE))
        # The shared score parser still reads these numbers. A private
        # receipt cannot sign two different counts from one text node.
        clean = html().replace(node('clear_cnt', '5回'), '')
        for malformed, field in (
            (html().replace('8回', '8点'), 'stage_cnt'),
            (html().replace('900,000点', '900,000回'), 'high_score'),
            (html().replace('5回', '5点'), 'clear_cnt'),
            (clean.replace('class="stage_cnt"', 'class="stage_cnt clear_cnt"'), 'stage_cnt'),
            (clean.replace('8回', node('clear_cnt', '8回')), 'stage_cnt'),
            (html().replace('0回', '0点'), 'full_combo_cnt'),
            (html() + STATUS.replace('best_score_icon', 'another_icon'), 'best_score_rank'),
            (html().replace('best_score_rank_', 'other.png?ref=best_score_rank_'), 'best_score_rank'),
            (html().replace('best_score_rank_', 'best_score_rank_6_640-best_score_rank_'), 'best_score_rank'),
            (html().replace('class="best_score_icon"', 'class="best_score_icon crown"'), 'best_score_rank'),
        ):
            with self.subTest(field=field, html=malformed):
                detail, observed = parse_observed_detail(malformed, '9', 4, START)
                self.assertEqual((detail.stage_cnt, detail.score), (8, 900000))
                self.assertNotIn(field, observed['required_counters'])
        split = html().replace('8回', '8</span><span>9回')
        detail, observed = parse_observed_detail(split, '9', 4, START)
        self.assertEqual(detail.stage_cnt, 89)
        self.assertNotIn('stage_cnt', observed['required_counters'])

    def test_explicit_zeros_vs_scraper_defaults(self):
        for malformed in ('', node('full_combo_cnt', '--'), node('full_combo_cnt', '0回') * 2):
            altered = html().replace(node('full_combo_cnt', '0回'), malformed)
            detail, observed = parse_observed_detail(altered, '9', 4, START)
            self.assertEqual(detail.full_combo_cnt, 0)
            self.assertNotIn('full_combo_cnt', observed['required_counters'])

    def test_actual_save_exact_receipt_and_locked_rows(self):
        from taiko_bot.runtime.player.center import userdata_storage
        with tempfile.TemporaryDirectory(dir=os.environ.get('QA_RUN_TMPDIR')) as root:
            base = Path(root)
            state = base / 'makina'
            chart = 'song:9:course:4'
            ids = {chart: chart}
            source = PublicationStore(base / 'userdata', '7')
            detail, proof = parse_observed_detail(html(), '9', 4, START)
            self.assertEqual(set(proof['required_counters']), set(CUMULATIVE))
            user = dict(songs=[score_detail_to_userdata_record(detail)])
            callback = after_commit(state, '7', user, {(9, 4): proof})
            def extra_commit(*args, publication_store, **kwargs):
                publication_store.commit({'history/data_20261201_120000.json': b'{}'})
            model = SimpleNamespace(capture_snapshot=extra_commit)
            with source.exclusive(), patch.dict(sys.modules, {'taiko_bot.runtime.player.center.daily_ability': model}):
                userdata_storage.save_userdata('7', user, source='hiroba', publication_store=source, on_commit=callback)
                latest = source.view()
                view = source.reader()
                self.assertNotIn(b'_hiroba_observation', view.current_raw())
                self.assertNotIn(b'required_counters', view.current_raw())
                current = json.loads(view.current_raw())
                self.assertEqual(read_proofs(state, '7', latest, current, ids), {chart: proof})
                write_proofs(state, '7', latest, current['songs'], {chart: dict(proof, started_at='2099-12-01T10:01:00+08:00')})
                self.assertEqual(read_proofs(state, '7', latest, current, ids), {chart: proof})
                self.assertEqual(read_proofs(state, '8', latest, current, ids), {})
                changed = deepcopy(current)
                changed['songs'][0]['stage_cnt'] += 1
                self.assertEqual(read_proofs(state, '7', latest, changed, ids), {})
                self.assertEqual(read_proofs(state, '7', dict(latest, sequence=99), current, ids), {})
                self.assertEqual(read_proofs(state, '7', latest, current, {}), {})
                first = view.parent(max_metadata_bytes=1024 * 1024)
                self.assertEqual(read_proofs(state, '7', first.manifest, current, ids), {chart: proof})
                self.assertEqual(state.stat().st_mode & 0o077, 0)
                bad_root = base / 'linked'
                bad_root.symlink_to(state, target_is_directory=True)
                self.assertEqual(read_proofs(bad_root, '7', latest, current, ids), {})
                self.assertEqual(read_proofs(Path('relative'), '7', latest, current, ids), {})
                data = list(state.rglob('*.json'))[0].read_text()
                self.assertNotIn('900000', data)

                # Production lock merge retains the previous score object,
                # even if the fetched and retained rows have identical values.
                with patch.object(userdata_storage, '_runtime_root', return_value=base), patch.object(
                        userdata_storage, '_load_locked_song_keys', return_value={(9, 4)}):
                    userdata_storage.save_userdata('7', user, source='hiroba', publication_store=source, on_commit=callback)
                self.assertEqual(read_proofs(state, '7', source.view(), source.reader().decoded(), ids), {})

                # A failed optional write cannot abort or roll back the owner
                # score commit, or manufacture a positive private receipt.
                previous = source.view()['sequence']
                def broken(*args):
                    raise OSError('synthetic receipt disk failure')
                with patch.object(userdata_storage, '_load_locked_song_keys', return_value=set()), self.assertLogs(
                        userdata_storage.__name__, level='ERROR'):
                    userdata_storage.save_userdata('7', user, source='hiroba', publication_store=source, on_commit=broken)
                self.assertGreater(source.view()['sequence'], previous)
                self.assertEqual(read_proofs(state, '7', source.view(), source.reader().decoded(), ids), {})
