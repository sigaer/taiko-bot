from pathlib import Path
import json
import os
import tempfile
from types import SimpleNamespace
import unittest

from scripts.recommendation_pilot.inputs_r171 import FILES, pin_inputs, verify_sources, rebuild_private_scoreline


class ReplayInputTests(unittest.TestCase):
    def test_public_copy_never_copies_player_and_does_not_write_business(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as tmp:
            root=Path(tmp); source=root/'business'; songs=source/'songs'; songs.mkdir(parents=True)
            for name in FILES:
                (songs/name).write_text('[]')
            (source/'userdata').mkdir(); (source/'userdata/private').write_text('must-not-copy')
            manifest=pin_inputs(source,root/'snapshot')
            self.assertEqual(set(manifest),set(FILES))
            self.assertFalse((root/'snapshot/userdata').exists())
            self.assertTrue(all((root/'snapshot/songs'/n).stat().st_mode & 0o777==0o600 for n in FILES))
            verify_sources(source,manifest)
            (root/'snapshot/songs/song_data.json').write_text('[1]')
            verify_sources(source,manifest)
            self.assertEqual((songs/'song_data.json').read_text(),'[]')
            (songs/'song_data.json').write_text('[2]')
            with self.assertRaisesRegex(ValueError,'source advanced'):
                verify_sources(source,manifest)

    def test_private_rebuild_records_semantic_equality_without_hiding_byte_change(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as tmp:
            path=Path(tmp)/'unified.json'; path.write_text('[{"id":1}]')
            def rebuild():
                path.write_text(json.dumps([{'id':1}],indent=2))
                return 1,1
            result=rebuild_private_scoreline(SimpleNamespace(UNIFIED_PATH=path,rebuild_scoreline_dataset=rebuild),
                {'taiko_goku_onis.json':{'sha256':'original'}})
            self.assertTrue(result['semanticContentUnchanged'])
            self.assertNotEqual(result['derivedSha256'],result['sourceSha256'])

    def test_no_in_business_snapshot_or_overwrite(self):
        with tempfile.TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as tmp:
            root=Path(tmp)
            with self.assertRaises(ValueError):pin_inputs(root,root/'snapshot')
            existing=root/'existing'; existing.mkdir(); (existing/'sentinel').write_text('keep')
            with self.assertRaises(FileExistsError):pin_inputs(root/'other',existing)
            self.assertEqual((existing/'sentinel').read_text(),'keep')
