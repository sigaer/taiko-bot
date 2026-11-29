"""Run under the existing memory wrapper; all test data is synthetic and isolated."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT / 'tests/recommendation_pilot'), str(Path(__file__).parent)]
# Exercise the unchanged Core source bundled at this exact candidate revision.
spec = importlib.util.spec_from_file_location('sakura_taiko_core', ROOT / 'packages/sakura-taiko-core/core/__init__.py',
    submodule_search_locations=[str(ROOT / 'packages/sakura-taiko-core/core')])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
scratch = Path(os.environ['QA_RUN_TMPDIR'])
for name in ('TAIKO_CENTER_ROOT', 'TAIKO_RUNTIME_ROOT', 'TAIKO_STORAGE_DIR', 'TAIKO_USERDATA_DIR'):
    os.environ[name] = str(scratch / name)
os.environ['TAIKO_RUNTIME_ENV_FILE'] = str(scratch / 'absent.env')
violations = []
def guard(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen'):
        violations.append(event)
        raise AssertionError('Network/process access forbidden in pilot QA')
    if event == 'open' and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0])).resolve()
        protected = ('/home/sigaer/taiko', '/home/sigaer/git', '/etc/taiko', '/root/.ossutil')
        if any(str(path).startswith(p) for p in protected) and not path.is_relative_to(Path(os.environ['QA_RUN_DIR'])):
            violations.append(str(path))
            raise AssertionError('Production data read/write forbidden')
sys.addaudithook(guard)
patterns = ('test_feedback_evaluation.py', 'test_host.py') if '--bot-only' in sys.argv else ('test_*.py',)
if '--handoff-only' in sys.argv:
    patterns = ('test_agent_handoff.py', 'test_contract.py', 'test_host.py')
suite = unittest.TestSuite()
if '--report-only' not in sys.argv:
    for pattern in patterns:
        suite.addTests(unittest.defaultTestLoader.discover(str(ROOT / 'tests/recommendation_pilot'), pattern=pattern))
result = unittest.TextTestRunner(verbosity=2).run(suite)
if result.wasSuccessful() and not violations and not {'--bot-only', '--handoff-only'}.intersection(sys.argv):
    from evaluate import build_report
    report = build_report()
    (Path(os.environ['QA_EVIDENCE_DIR']) / 'comparison.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
print(json.dumps(dict(testsRun=result.testsRun, failures=len(result.failures), errors=len(result.errors), guardViolations=len(violations))))
raise SystemExit(0 if result.wasSuccessful() and not violations else 1)
