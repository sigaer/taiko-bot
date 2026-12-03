"""Bounded pure/data/renderer regression entry; never simulates a QQ conversation."""
import os
from pathlib import Path
import sys
import unittest


def main():
    if not os.environ.get('QA_RUN_ID') or not os.environ.get('QA_RUN_TMPDIR'):
        raise SystemExit('Run through the existing memory QA vault')
    root = Path(__file__).resolve().parents[2]
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(root), str(root / 'tests/makina')]
    modules = sys.argv[1:] or [
        'test_legacy_metrics', 'test_legacy_history', 'test_legacy_ledger', 'test_legacy_ui',
        'test_engine', 'test_collection', 'test_adaptive', 'test_evidence',
        'test_album.AlbumPages.test_all_pages_png_and_button_routes', 'test_presentation',
        'test_controls.ControlsTests.test_task_navigation_and_every_button_use_makina_prefix',
        'test_controls.ControlsTests.test_contextual_pages_and_acceptance_use_only_normal_commands',
    ]
    suite = unittest.defaultTestLoader.loadTestsFromNames(modules)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return int(not result.wasSuccessful())


if __name__ == '__main__':
    raise SystemExit(main())
