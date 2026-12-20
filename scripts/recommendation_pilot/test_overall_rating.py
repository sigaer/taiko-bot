"""Directed synthetic unit/host checks under the existing memory QA wrapper."""
import importlib.util
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
if not os.environ.get('QA_RUN_ID') or len(sys.argv) != 2 or sys.argv[1] not in ('unit', 'center', 'client'):
    raise SystemExit('Run unit/center/client using the existing memory QA wrapper.')
scratch = Path(os.environ['QA_RUN_TMPDIR']).resolve()
evidence = Path(os.environ['QA_EVIDENCE_DIR']).resolve()
sys.path[:0] = [str(ROOT), str(ROOT/'packages/taiko-application/src'), str(ROOT/'tests/recommendation')]
spec = importlib.util.spec_from_file_location('sakura_taiko_core', ROOT/'packages/sakura-taiko-core/core/__init__.py',
    submodule_search_locations=[str(ROOT/'packages/sakura-taiko-core/core')])
core = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = core
spec.loader.exec_module(core)
for name in ('TAIKO_BOT_ROOT', 'TAIKO_CENTER_ROOT', 'TAIKO_RUNTIME_ROOT', 'TAIKO_USERDATA_DIR', 'TAIKO_STORAGE_DIR'):
    os.environ[name] = str(scratch/'center')
os.environ['TAIKO_RUNTIME_ENV_FILE'] = str(scratch/'absent.env')
os.environ['MPLCONFIGDIR'] = str(scratch/'matplotlib')
violations = []


def guard(event, args):
    if (event == 'subprocess.Popen' and args[0] in ('fc-list', '/usr/bin/fc-list')
            and tuple(args[1]) in (('fc-list', '--help'),
                                  ('fc-list', '--format=%{file}' + chr(92) + 'n'))):
        return  # Matplotlib's read-only public system font discovery.
    if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen', 'sqlite3.connect', 'os.system'):
        violations.append(event)
        raise AssertionError('External access forbidden in recommendation QA')
    if event == 'open' and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0])).resolve()
        if path.is_relative_to(scratch) or path.is_relative_to(evidence):
            return
        if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            violations.append('write outside QA')
            raise AssertionError(violations[-1])
        if str(path).startswith(('/home/sigaer/taiko', '/home/sigaer/git', '/etc/taiko')) and not path.is_relative_to(ROOT):
            violations.append('production read')
            raise AssertionError(violations[-1])


sys.addaudithook(guard)
if sys.argv[1] == 'unit':
    suite = unittest.defaultTestLoader.loadTestsFromNames([
        'test_overall_rating', 'test_overall_rating_render', 'test_recommendation_hot_paths',
        'test_overall_support', 'test_overall_ease_pilot'])
    successful = unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful()
else:
    from dimension_v2 import smoke
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(dir=scratch) as directory:
        smoke(Path(directory), sys.argv[1])
    successful = True
print(f'{sys.argv[1]} checks passed: {successful}; external access violations: {len(violations)}')
raise SystemExit(0 if successful and not violations else 1)
