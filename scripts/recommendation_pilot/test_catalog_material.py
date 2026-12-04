"""Bounded synthetic catalog refresh and recommendation lifecycle regression."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
scratch = Path(os.environ['QA_RUN_TMPDIR'])
sys.path[:0] = [str(ROOT), str(ROOT / 'tests/recommendation_pilot'), str(ROOT / 'packages/taiko-application/src')]
sys.dont_write_bytecode = True
os.environ.update(TAIKO_CENTER_ROOT=str(scratch), TAIKO_COMPUTE_ONLY='1',
                  TAIKO_RUNTIME_ENV_FILE=str(scratch / 'absent.env'))


def guard(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen'):
        raise AssertionError('Network and subprocesses forbidden in synthetic QA')
    if event == 'open' and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0])).resolve()
        if any(path.is_relative_to(p) for p in (
                '/home/sigaer/taiko', '/home/sigaer/.taiko-owner-review', '/home/sigaer/git')):
            raise AssertionError('Production data access forbidden in synthetic QA')


sys.addaudithook(guard)
from PIL import Image
assets = scratch / 'assets'
(assets / 'templates').mkdir(parents=True)
(assets / 'fonts').mkdir()
Image.new('RGB', (32, 32), '#eeeeee').save(assets / 'templates/dani_up.png')
font = Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')
if not font.is_file():
    font = Path('/usr/share/fonts/SourceHanSansCN-Medium.otf')
for name in ('FZPW_GBK.ttf', 'DDFont.ttf'):
    (assets / 'fonts' / name).symlink_to(font)
suite = unittest.TestSuite()
for pattern in ('test_catalog_material.py', 'test_catalog_maintenance.py', 'test_full_specialist.py', 'test_batch_r21.py',
                'test_unified_publication_r21.py', 'test_presentation_r21.py'):
    suite.addTests(unittest.defaultTestLoader.discover(str(ROOT / 'tests/recommendation_pilot'), pattern=pattern))
raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
