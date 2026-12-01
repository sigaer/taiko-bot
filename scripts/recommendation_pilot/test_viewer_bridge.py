"""Run independent bridge API and the directly affected existing projection/batch contracts in bounded QA."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT/'packages/taiko-application/src'), str(ROOT/'tests/recommendation_pilot')]

if __name__ == '__main__':
    if not os.environ.get('QA_RUN_ID'):
        raise SystemExit('Use the existing memory run_qa.sh wrapper.')
    os.environ['TAIKO_RUNTIME_ENV_FILE'] = str(Path(os.environ['QA_RUN_TMPDIR'])/'absent.env')
    names = ('test_viewer_facts', 'test_viewer_bridge', 'test_batch_r21', 'test_presentation_r21', 'test_unified_publication_r21')
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    sys.exit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
