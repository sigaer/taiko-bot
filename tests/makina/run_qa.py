"""Bounded synthetic replay. Run with the existing scripts/memory/run_qa.sh."""
import filecmp
import os
from pathlib import Path
import shutil
import sys
from urllib.parse import unquote, urlsplit
import unittest


def main():
    root = Path(__file__).resolve().parents[2]
    scratch = Path(os.environ['QA_RUN_TMPDIR']).resolve(strict=True)
    evidence = Path(os.environ['QA_EVIDENCE_DIR']).resolve(strict=True)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(root))
    sys.path.insert(0, str(root / 'packages/taiko-application/src'))
    # The card tests read the installed display font to check its character coverage.
    read_roots = (root, Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve(), Path('/usr/share/zoneinfo'),
                  Path('/usr/share/fonts'))
    violations = []

    def guard(event, args):
        if event == 'open' and isinstance(args[0], (bytes, str)):
            path = Path(os.fsdecode(args[0])).resolve()
            if any(path.is_relative_to(base) for base in (evidence, scratch)):
                return
            if any(path.is_relative_to(base) for base in read_roots) and not (
                    args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)):
                return
        elif event == 'sqlite3.connect':
            name = os.fsdecode(args[0])
            if name.startswith('file:'):
                parts = urlsplit(name)
                name = unquote(parts.path) if not parts.netloc else ''
            if name and Path(name).resolve().is_relative_to(scratch):
                return
        elif event not in ('socket.connect', 'socket.getaddrinfo', 'sqlite3.connect', 'subprocess.Popen', 'os.system'):
            return
        violations.append(event)
        raise AssertionError(f'Unexpected external access during Makina QA: {event} {args[0]!r}')

    sys.addaudithook(guard)
    from scripts.makina.simulate_economy import main as simulate

    sheet_only = '--sheet-only' in sys.argv
    specialist_only = '--specialist-only' in sys.argv
    patterns = next((arg.split('=', 1)[1].split(',') for arg in sys.argv if arg.startswith('--patterns=')), None)
    if sheet_only:
        # Use a public system font and an otherwise empty synthetic asset tree.
        # No production resource directory is read for the recommendation UI.
        center = scratch / 'sheet-center'
        fonts = center / 'assets/fonts'
        fonts.mkdir(parents=True, exist_ok=True)
        for name in ('FZPW_GBK.ttf', 'DDFont.ttf'):
            shutil.copyfile('/usr/share/fonts/SourceHanSansCN-Medium.otf', fonts / name)
        os.environ['TAIKO_CENTER_ROOT'] = str(center)
        suite = unittest.TestSuite()
        for pattern in ('test_batch_r21.py', 'test_presentation_r21.py', 'test_recap_r21.py', 'test_r3_display_capacity.py'):
            suite.addTests(unittest.defaultTestLoader.discover(str(root / 'tests/recommendation_pilot'), pattern=pattern))
    elif specialist_only:
        suite = unittest.TestSuite()
        for directory, patterns in (
                ('recommendation_pilot', ('test_specialist_direction.py', 'test_full_specialist.py',
                                           'test_specialist_round3.py', 'test_nearest_equivalence.py')),
                ('recommendation', ('r3_special.py',))):
            for pattern in patterns:
                suite.addTests(unittest.TestLoader().discover(str(root / 'tests' / directory), pattern=pattern))
    elif patterns:
        suite = unittest.TestSuite()
        for pattern in patterns:
            suite.addTests(unittest.defaultTestLoader.discover(str(root / 'tests/makina'), pattern=pattern))
    elif '--reports-only' in sys.argv:
        suite = unittest.TestSuite()
    else:
        suite = unittest.defaultTestLoader.discover(str(root / 'tests/makina'), pattern='test_evidence.py' if '--evidence-only' in sys.argv else 'test_rotation_route.py' if '--rotation-only' in sys.argv else 'test_week_continuity.py' if '--continuous-only' in sys.argv else 'test*.py')
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        return 1
    if patterns or sheet_only or specialist_only or '--continuous-only' in sys.argv or '--rotation-only' in sys.argv or '--evidence-only' in sys.argv:
        if violations:
            raise RuntimeError(f'QA guard recorded {len(violations)} violations')
        print('Directed synthetic checks passed; external access violations: 0')
        return 0
    output = evidence / 'replay'
    sys.argv[1:] = ['--output-dir', str(output)]
    if simulate():
        return 1
    tracked = root / 'reports/makina'
    files = sorted(path.name for path in tracked.glob('r0.1.1-*'))
    if not files or files != sorted(path.name for path in output.iterdir()):
        raise RuntimeError('Report file list differs from the checked-in candidate')
    for name in files:
        if not filecmp.cmp(tracked / name, output / name, shallow=False):
            raise RuntimeError(f'Report replay differs for {name}')
    from scripts.makina.simulate_continuous_economy import write as continuous_report
    candidate_output = evidence / 'continuous-replay'
    continuous_report(candidate_output)
    for path in candidate_output.iterdir():
        if not filecmp.cmp(tracked / path.name, path, shallow=False):
            raise RuntimeError(f'Continuous candidate report differs for {path.name}')
    if violations:
        raise RuntimeError(f'QA guard recorded {len(violations)} violations')
    print(f'{len(files)} report files reproduced byte for byte; external access violations: 0')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
