"""Only the four Phase 2 suites, using the existing isolated QA wrapper."""
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.dont_write_bytecode=True
sys.path[:0]=[str(ROOT),str(ROOT/'packages/taiko-application/src'),str(ROOT/'tests/recommendation_pilot')]
if __name__=='__main__':
    from scripts.recommendation_pilot.real_owner_review import bootstrap
    bootstrap(ROOT,Path('/dev/null'))
    suite=unittest.defaultTestLoader.discover(str(ROOT/'tests/recommendation_pilot'),pattern='test_p2_*.py')
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
