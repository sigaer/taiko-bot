"""Targeted synthetic suite, under the existing serialized memory wrapper."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT),str(ROOT/'packages/taiko-application/src'),str(ROOT/'tests/recommendation_pilot')]
if __name__ == '__main__':
    from scripts.recommendation_pilot.real_owner_review import bootstrap
    bootstrap(ROOT, Path('/dev/null'))
    names = ['test_portfolio_'+name for name in ('composer','pb','flag','specialist','crown')]
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
