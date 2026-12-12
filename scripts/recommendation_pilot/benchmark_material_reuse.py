"""Pinned M0 versus candidate: private inputs stay in RAM, only aggregates leave.

Run with the memory QA vault. No production batch DB or score writer is opened.
The baseline is a detached, unchanged checkout. Candidate requests share one
worker, including A/B/C/A replay to detect public-cache contamination.
"""
import argparse
from contextlib import ExitStack, nullcontext
from datetime import datetime, timezone
from hashlib import sha256
import itertools
import json
import os
from pathlib import Path
import resource
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.calculation_worker import CalculationWorker, public_revision
from material_reuse_inputs import pinned_inputs
from evidence_comparison import schedule


LOADER = '''import sys,runpy,os
from datetime import datetime
sys.path.insert(0,sys.argv[1])
os.environ['TAIKO_COMPUTE_ONLY']='1'
os.environ['TAIKO_CENTER_ROOT']=sys.argv[3]
if '--profile-stages' in sys.argv:
 os.environ['OPENBLAS_NUM_THREADS']='1'
from taiko_bot.portfolio import r3_generator,generator
at=datetime.fromisoformat(sys.argv[2])
class Clock(datetime):
 @classmethod
 def now(cls,tz=None): return at.astimezone(tz)
r3_generator.datetime=generator.datetime=Clock
if '--instrument' in sys.argv:
 sys.path.insert(0,sys.argv[sys.argv.index('--instrument')+1])
 if '--profile-evidence' in sys.argv and sys.argv[sys.argv.index('--profile-evidence')+1] == 'audit':
  import evidence_comparison
  evidence_comparison.install()
 elif '--profile-evidence' in sys.argv:
  import evidence_profile
  evidence_profile.install(sys.argv[sys.argv.index('--profile-evidence')+1])
 else:
  import stage_profile
  stage_profile.install()
else:
 runpy.run_module('taiko_bot.portfolio.worker',run_name='__main__')
'''


def command(source, at, center, *, serve=False):
    return [sys.executable, '-I', '-B', '-u', '-c', LOADER, str(source), at.isoformat(), str(center),
            *(['--serve'] if serve else [])]


def canonical(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':')).encode()


def child_cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def worker_cpu(worker):
    if worker.process is None:
        return 0.0
    fields = Path(f'/proc/{worker.process.pid}/stat').read_text().rsplit(')', 1)[1].split()
    # utime, stime and the CPU time of all joined scoring children.
    return sum(map(int, fields[11:15])) / os.sysconf('SC_CLK_TCK')


def mismatch(left, right, path='$'):
    """Report a schema location, never a player value or dictionary key."""
    if type(left) is not type(right):
        return path + '/type'
    if isinstance(left, dict):
        if left.keys() != right.keys():
            return path + '/keys'
        for index, key in enumerate(left):
            if result := mismatch(left[key], right[key], path + '/field-' + str(index)):
                return result
    elif isinstance(left, list):
        if len(left) != len(right):
            return path + '/length'
        for index, (a, b) in enumerate(zip(left, right)):
            if result := mismatch(a, b, path + '/' + str(index)):
                return result
    elif left != right:
        return path
    return None


def replay(material, current, at):
    from taiko_bot.portfolio import batch, policy
    from taiko_bot.portfolio.contracts import plain
    from taiko_bot.portfolio.presentation import project_bot, project_held
    connect = sqlite3.connect
    uri = 'file:material-reuse-replay?mode=memory&cache=shared'
    with TemporaryDirectory(dir=os.environ['QA_RUN_TMPDIR']) as directory, ExitStack() as stack:
        anchor = connect(uri, uri=True)
        stack.callback(anchor.close)
        stack.enter_context(patch.object(batch.sqlite3, 'connect', lambda *a, **k: connect(uri, uri=True)))
        stack.enter_context(patch.object(batch, '_time', lambda: at.isoformat()))
        stack.enter_context(patch.object(batch, 'uuid4', lambda: SimpleNamespace(hex='fixed-batch')))
        ledger = batch.BatchStore(Path(directory), 'synthetic-replay', makina_root=None)
        options = dict(sequence=1, policy_version=policy.R3, material_key='pinned')
        first = ledger.query('pinned-publication', digest(current), current, lambda: material, **options)
        result = [plain(project_bot(first))]
        previous = first
        for _ in range(2):
            sheet = project_bot(previous)
            ledger.deliver(previous['batchId'], sheet.action_ids, record_sheet=True, timestamp=at.isoformat())
            result.append(plain(project_held(ledger.held_sheet(), {})))
            def forbid_build():
                raise AssertionError('rotation rebuilt frozen pool')
            previous = ledger.query('pinned-publication', digest(current), current, forbid_build,
                operation='rotate', previous_families=[a['family'] for a in previous['displayActions']], **options)
            result.append(plain(project_bot(previous)))
        assert anchor.execute('PRAGMA integrity_check').fetchone() == ('ok',)
        assert not anchor.execute('PRAGMA foreign_key_check').fetchall()
        return canonical(result)


def benchmark(args):
    from taiko_store.publication import PublicationStore
    from taiko_store.reader import ScoreReadView
    from taiko_bot.portfolio.batch import BatchStore
    from taiko_bot.portfolio import policy
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=args.baseline, text=True).strip():
        raise ValueError('M0 checkout must remain unchanged')
    baseline_sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=args.baseline, text=True).strip()
    pid = int(subprocess.check_output(['systemctl', 'show', args.service, '-p', 'MainPID', '--value'], text=True))
    values = dict(item.split(b'=', 1) for item in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0') if b'=' in item)
    state = Path(os.fsdecode(values[b'TAIKO_R21_STATE']))
    data = Path(os.fsdecode(values.get(b'TAIKO_CENTER_ROOT', b'/home/sigaer/taiko')))
    userdata = Path(os.fsdecode(values.get(b'TAIKO_USERDATA_DIR', os.fsencode(data/'userdata'))))
    at = datetime.now(timezone.utc)
    snapshots = []
    for player in itertools.islice(BatchStore.enrolled(state), 12):
        source = PublicationStore(userdata, player, read_only=True)
        with source.shared():
            manifest = source.view()
            if not manifest:
                continue
            view = ScoreReadView(source, manifest, source._lease_token)
            current, observed = view.decoded(), view.file_times('current')['mtime']
        if not current.get('songs') or observed > at.timestamp():
            continue
        snapshots.append(dict(root=str(state), songs=str(data/'songs'), player=player,
            publication=manifest['commitId'], fingerprint=digest(current), current=current,
            observed_at=observed, policy=policy.R3))
    snapshots.sort(key=lambda r: len(r['current']['songs']))
    indices = sorted({round(i * (len(snapshots)-1) / max(1, args.samples-1)) for i in range(args.samples)})
    cases = [snapshots[i] for i in indices]
    if len(cases) != args.samples:
        raise ValueError('not enough bounded native samples')
    with pinned_inputs(state, data/'songs', cases, os.environ['QA_RUN_TMPDIR']) as pinned:
        measure(args, pinned, at, baseline_sha)


def measure(args, cases, at, baseline_sha):
    from taiko_bot.portfolio import policy
    state, songs = Path(cases[0]['root']), Path(cases[0]['songs'])
    public_key = public_revision(state, songs)
    input_keys = [policy.material_key(state, r['player'], songs) for r in cases]
    references, displays, rows = {}, {}, []
    evidence_mode = getattr(args, 'profile_evidence', None)
    control = getattr(args, 'control', None)
    evidence_hashes = {}
    profiled = set()
    if args.profile_stages:
        from stage_profile import sample_memory
        profiled.add('candidate')
        if args.profile_both:
            profiled.update(('M0', 'P3-1'))

    class Candidate(CalculationWorker):
        def __init__(self, source, arm):
            super().__init__()
            self.source = source
            self.arm = arm

        def command(self):
            cmd = command(self.source, at, songs.parent, serve=True)
            if args.profile_stages:
                cmd.append('--profile-stages')
                if self.arm in profiled:
                    cmd.extend(['--instrument', str(Path(__file__).resolve().parent)])
                    if evidence_mode:
                        cmd.extend(['--profile-evidence', evidence_mode])
            return cmd

    workers = {'candidate': Candidate(args.candidate, 'candidate'),
               'M0': Candidate(args.baseline, 'M0') if args.reuse_baseline_worker else None}
    if control:
        if subprocess.check_output(['git', 'status', '--porcelain'], cwd=control).strip():
            raise ValueError('P3-1 checkout must remain unchanged')
        control_sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=control, text=True).strip()
        workers['P3-1'] = Candidate(control, 'P3-1')
    try:
        for round_index, case_index, arms in schedule(args.rounds, len(cases), bool(control)):
            request = cases[case_index]
            for arm in arms:
                active_worker = workers[arm]
                cold = round_index == 0 and (not control or case_index == 0)
                if args.profile_stages and cold:
                    active_worker.close()
                cpu_before = child_cpu() if active_worker is None else worker_cpu(active_worker)
                sampling = sample_memory(active_worker) if args.profile_stages else nullcontext()
                with sampling as memory:
                    started = perf_counter()
                    if active_worker is None:
                        result = subprocess.run(command(args.baseline, at, songs.parent),
                            input=json.dumps(request, ensure_ascii=False, allow_nan=False).encode(),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
                        if result.returncode:
                            raise RuntimeError('M0 worker failed; private stderr was not exported')
                        material = json.loads(result.stdout)
                    else:
                        material = active_worker.calculate(request, timeout=180)
                    seconds = perf_counter() - started
                    cpu = (child_cpu() if active_worker is None else worker_cpu(active_worker)) - cpu_before
                stages = None
                if arm in profiled:
                    stages, material = material['profile'], material['original']
                if evidence_mode == 'audit':
                    checksum = stages['evidenceSHA256']
                    if evidence_hashes.setdefault(case_index, checksum) != checksum:
                        raise AssertionError('ordered chart evidence differs')
                if case_index not in references:
                    references[case_index] = material
                    displays[case_index] = replay(material, request['current'], at)
                difference = mismatch(references[case_index], material)
                if difference or canonical(references[case_index]) != canonical(material):
                    raise AssertionError('full material differs at ' + str(difference))
                if displays[case_index] != replay(material, request['current'], at):
                    raise AssertionError('first sheet, held view or two rotations differ')
                if public_revision(state, songs) != public_key or policy.material_key(
                        state, request['player'], songs) != input_keys[case_index]:
                    raise AssertionError('pinned public or private inputs changed')
                row = dict(case=case_index+1, rows=len(request['current']['songs']), round=round_index+1,
                           arm=arm, seconds=round(seconds, 4), cpuSeconds=round(cpu, 4),
                           candidates=len(material['candidatePool']),
                           materialSHA256=sha256(canonical(material)).hexdigest(), exact=True, replayExact=True)
                if args.profile_stages:
                    row.update(cold=cold, memory=memory)
                    if stages is not None:
                        row['evidence' if evidence_mode else 'stages'] = stages
                rows.append(row)
                print(json.dumps(row), flush=True)
    finally:
        for active_worker in workers.values():
            if active_worker is not None:
                active_worker.close()
    report = dict(schema=1, baselineSHA=baseline_sha, decisionTime=at.isoformat(),
                  candidateSHA=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=args.candidate, text=True).strip(),
                  baselineExecution='reusable worker' if args.reuse_baseline_worker else 'one-shot worker',
                  candidateExecution='reusable worker',
                  comparison='all material fields, order, first sheet, held view and two rotations',
                  inputStorage='sealed anonymous memory files; player scores in pipes only',
                  rawPlayerDataExported=False, productionWrites=False, measurements=rows)
    if control:
        report['controlSHA'] = control_sha
    filename = 'stage-profile.json' if args.profile_stages else 'material-reuse.json'
    if evidence_mode:
        filename = f'evidence-{evidence_mode}.json'
    destination = Path(os.environ['QA_EVIDENCE_DIR'])/filename
    destination.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(dict(status='passed', comparisons=len(rows), report=str(destination))), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--control', type=Path,
                        help='add a clean P3-1 control, run small / interleaved large rounds / small')
    parser.add_argument('--candidate', type=Path, default=ROOT)
    parser.add_argument('--service', default='taiko-bot.service')
    parser.add_argument('--samples', type=int, choices=(1, 2, 3), default=3)
    parser.add_argument('--rounds', type=int, choices=range(1, 7), default=2)
    parser.add_argument('--reuse-baseline-worker', action='store_true',
                        help='compare neighbor changes with both interpreters retaining public material')
    parser.add_argument('--profile-stages', action='store_true',
                        help='compare plain and timed workers using one cold round then warm rounds')
    parser.add_argument('--profile-both', action='store_true',
                        help='apply identical stage probes to M0 and candidate (implies --profile-stages)')
    parser.add_argument('--profile-evidence', choices=('time', 'count', 'audit'),
                        help='time attachment, count visits or verify ordered chart evidence and final collection')
    args = parser.parse_args()
    if args.profile_evidence and args.profile_stages:
        parser.error('run evidence and general stage probes separately')
    if args.control and args.samples != 2:
        parser.error('--control requires --samples 2')
    if args.profile_evidence == 'audit':
        args.profile_both = True
    if args.profile_both or args.profile_evidence:
        args.profile_stages = True
    if args.profile_stages or args.control:
        args.reuse_baseline_worker = True
    benchmark(args)
