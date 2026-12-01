"""Run the candidate's targeted synthetic contracts inside the center QA wrapper."""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT),str(ROOT/'packages/taiko-application/src'),str(ROOT/'tests/recommendation_pilot')]

if __name__ == '__main__':
    os.environ['TAIKO_RUNTIME_ENV_FILE'] = str(Path(os.environ['QA_RUN_TMPDIR'])/'absent.env')
    names = ('test_presentation_r21','test_batch_r21','test_outcomes_r21','test_flag_fit_r21',
             'test_accepted_scores_r21','test_cn_shelf_r21','test_unified_publication_r21','test_portfolio_composer','test_portfolio_flag',
             'test_portfolio_pb','test_p2_achievement')
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    sys.exit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
