"""Isolated Makina ESE checks, without the host parser or a database."""
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from maintenance.da2.production.makina import check_ese


class MountTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.old, self.live = root / 'old', root / 'published'
        for folder in (self.old, self.live):
            (folder / '01 Pop').mkdir(parents=True)
            (folder / '01 Pop/曲.tja').write_bytes(b'chart')
            (folder / '01 Pop/wave.ogg').write_bytes(b'audio')
        self.revision = root / 'revision'
        self.revision.write_bytes(b'a' * 40)
        spec = spec_from_file_location('makina_adapter', Path(check_ese.__file__).with_name('adapter.py'))
        self.adapter = a = module_from_spec(spec)
        stub = SimpleNamespace(CONFIG=None, ROOTS=[self.live], groups=None)
        with patch.dict(sys.modules, review_service=stub), patch.object(sys, 'path', sys.path.copy()):
            spec.loader.exec_module(a)
        a.DA2_ESE = True
        a.ESE_REVISION = self.revision
        a.ESE_ROOT = a.LEGACY_ESE = self.live

    def check(self):
        return check_ese.check(self.old, self.live, self.revision)

    def test_legacy_git_is_out_of_scope_and_new_charts_counted(self):
        (self.old / '.git').mkdir()
        (self.old / '.git/blob.tja').write_bytes(b'object')
        (self.live / 'new.tja').write_bytes(b'new')
        self.assertEqual(self.check(), {'.tja': 1, '.ogg': 1, 'new': 1})

    def test_same_hash_other_path_is_insufficient(self):
        (self.live / '01 Pop/曲.tja').rename(self.live / 'elsewhere.tja')
        with self.assertRaisesRegex(ValueError, 'missing relative'):
            self.check()

    def test_drift_and_links_fail(self):
        wave = self.live / '01 Pop/wave.ogg'
        wave.write_bytes(b'wrong')
        with self.assertRaisesRegex(ValueError, 'mismatch'):
            self.check()
        wave.unlink()
        wave.symlink_to(self.old / '01 Pop/wave.ogg')
        with self.assertRaisesRegex(ValueError, 'link'):
            self.check()

    def test_pointer_even_if_identical(self):
        for folder in (self.live, self.old):
            (folder / '01 Pop/曲.tja').write_bytes(b'version https://git-lfs.github.com/spec/v1\n')
        with self.assertRaisesRegex(ValueError, 'pointer'):
            self.check()

    def test_opt_in_and_changed_bind_root(self):
        a = self.adapter
        a.LEGACY_ESE = self.old
        with self.assertRaises(RuntimeError):
            a.ese_stamp()
        a.DA2_ESE = False
        self.assertIsNone(a.ese_stamp())

    def test_same_root_read_write_is_insufficient(self):
        with patch.object(os, 'statvfs', return_value=SimpleNamespace(f_flag=0)):
            with self.assertRaises(RuntimeError):
                self.adapter.ese_stamp()

    @patch('os.statvfs', return_value=SimpleNamespace(f_flag=os.ST_RDONLY))
    def test_in_place_release_and_concurrent_publication(self, _statvfs):
        a = self.adapter
        def stamp():
            stream = BytesIO(b'      ' + json.dumps([[name, 'v', 2] for name in a.FILES]).encode())
            return a.generation(stream)
        first = stamp()
        self.assertIsNotNone(first)
        self.assertEqual(first, stamp())
        incoming = self.revision.with_name('next')
        incoming.write_bytes(b'b' * 40)
        incoming.replace(self.revision)
        self.assertNotEqual(first, stamp())
        with patch.object(a, 'ese_stamp', side_effect=[1, 2]):
            self.assertIsNone(stamp())
