"""Run only the R1.4 synthetic audit contracts in the existing QA vault."""
import os
from pathlib import Path
import sys
import unittest

if not os.environ.get('QA_RUN_TMPDIR'):
    raise SystemExit('Use the existing memory run_qa.sh wrapper')
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
sys.path.insert(0,str(root/'scripts/makina'))
suite=unittest.defaultTestLoader.discover(str(root/'tests/makina'),pattern='test_r14_audit.py')
raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
