"""Paired worker, memory batch, rotation and image cost on pinned native Publications."""
import argparse
from contextlib import ExitStack
from datetime import datetime
import json
import os
from pathlib import Path
import re
import resource
import sqlite3
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def measurement():
    """Measure the actual JSON worker entry under the same frozen decision clock."""
    from taiko_bot.portfolio import generator, r3_generator, r3_quality, r3_special, worker
    times = {}
    at = datetime.fromisoformat(sys.argv[2])

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at.astimezone(tz)

    def timed(key, original):
        def call(*args, **kwargs):
            started = perf_counter()
            value = original(*args, **kwargs)
            times[key] = times.get(key, 0) + perf_counter() - started
            return value
        return call

    with ExitStack() as patches:
        patches.enter_context(patch.object(generator, 'datetime', Clock))
        patches.enter_context(patch.object(r3_generator, 'datetime', Clock))
        for name, module, function in (
            ('sharedPreparation', r3_generator, 'prepare'),
            ('scoresAndCrowns', r3_quality, 'generate'),
            ('specialistRetrievalAndFusion', r3_special, 'generate'),
            ('fullGenerator', generator, 'generate'),
            ('fullGeneratorR3', r3_generator, 'generate'),
        ):
            patches.enter_context(patch.object(module, function, timed(name, getattr(module, function))))
        started = perf_counter()
        worker.main()
    times['jsonWorkerSeconds'] = perf_counter()-started
    times['peakRSSKiB'] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print('R3_QA_TIMING '+json.dumps(times), file=sys.stderr)


def hot_materials(snapshots, rounds, assets):
    """Isolate the held-sheet SQL/JSON cost of changing the contents of the pool."""
    from taiko_bot.portfolio.presentation import project_held, render_image
    from taiko_bot.portfolio.sheet_history import held

    output = {version: [] for version in snapshots}
    with ExitStack() as stack:
        ledgers = {}
        for version, snapshot in snapshots.items():
            db = sqlite3.connect(':memory:')
            stack.callback(db.close)
            db.row_factory = sqlite3.Row
            db.deserialize(snapshot)
            ledgers[version] = db
        for i in range(rounds + 1):
            versions = list(ledgers)
            for version in versions if i % 2 else reversed(versions):
                start = perf_counter()
                sheet = held(ledgers[version])
                read = perf_counter()
                render_image(project_held(sheet, {}), assets=assets)
                end = perf_counter()
                if i:
                    output[version].append(dict(sqlRead=read-start, pngAndProjection=end-read, total=end-start))
    return output


def benchmark(args):
    from taiko_store.publication import PublicationStore
    from taiko_store.reader import ScoreReadView
    from taiko_bot.portfolio import batch as batches, policy
    from taiko_bot.portfolio.acceptance import digest
    from taiko_bot.portfolio.presentation import project_bot, project_held, render_image

    cases = json.loads(args.cases.read_text())
    scratch = Path(os.environ['QA_RUN_TMPDIR'])
    for case_number, label in enumerate(args.labels):
        player, commit, _ = cases[label]
        if not isinstance(commit, str) or not re.fullmatch('[0-9a-f]{32}', commit):
            raise ValueError('invalid pinned commit')
        store = PublicationStore(args.data/'userdata', player, read_only=True)
        with store.shared():
            manifest = store._read_json(store.commits/(commit+'.json'))
            store._validate_manifest(manifest)
            if manifest['commitId'] != commit:
                raise ValueError('incorrect pinned Publication')
            view = ScoreReadView(store, manifest, store._lease_token)
            current = view.decoded()
            observed = view.file_times('current')['mtime']
        fingerprint = digest(current)
        snapshots = {}
        for version in (policy.LEGACY, policy.R3):
            if observed > args.at.timestamp():
                raise ValueError('Publication unavailable at the decision time')
            request = dict(root=str(args.state), player=player, publication=commit, fingerprint=fingerprint,
                current=current, songs=str(args.data/'songs'), observed_at=observed, policy=version)
            start = perf_counter()
            result = subprocess.run([sys.executable, '-I', '-B', __file__, '--worker', args.at.isoformat()],
                                    input=json.dumps(request, ensure_ascii=False), text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    env=dict(os.environ, TAIKO_CENTER_ROOT=str(args.data), TAIKO_COMPUTE_ONLY='1'),
                                    timeout=840)
            if result.returncode:
                raise RuntimeError(f'{label} {version} worker failed with exit {result.returncode}')
            times = json.loads(next(s[13:] for s in result.stderr.splitlines() if s.startswith('R3_QA_TIMING ')))
            material = json.loads(result.stdout)
            times['coldWorkerRoundTrip'] = perf_counter()-start
            # Only the player's public-facing goals and derived baseline enter SQLite,
            # and only in process memory. No production batch/ledger is attached.
            batch = batches.BatchStore(scratch/version/str(case_number), player, makina_root=None)
            open_db = sqlite3.connect
            uri = 'file:r3-runtime-benchmark?mode=memory&cache=shared'
            with ExitStack() as stack:
                anchor = open_db(uri, uri=True)
                stack.callback(anchor.close)
                stack.enter_context(patch.object(batches.sqlite3, 'connect', lambda *a, **kw: open_db(uri, uri=True)))
                stack.enter_context(patch.object(batches, '_time', lambda: args.at.isoformat()))
                opts = dict(sequence=manifest['sequence'], policy_version=version,
                            material_key='pinned' if version == policy.R3 else None)
                start = perf_counter()
                first = batch.query(commit, fingerprint, current, lambda: material, **opts)
                times['freezeAndSelect'] = perf_counter()-start
                start = perf_counter()
                first_sheet = project_bot(first)
                render_image(first_sheet, assets=args.data/'assets')
                times['firstRender'] = perf_counter()-start
                batch.deliver(first['batchId'], first_sheet.action_ids, record_sheet=True)
                previous = [a['family'] for a in first['displayActions']]
                start = perf_counter()
                render_image(project_held(batch.held_sheet(), {}, settlement=True), assets=args.data/'assets')
                times['settlementReadAndDraw'] = perf_counter()-start
                def no_rebuild():
                    raise ValueError('rotation rebuilt unexpired frozen input')
                start = perf_counter()
                second = batch.query(commit, fingerprint, current, no_rebuild, operation='rotate',
                                     previous_families=previous, **opts)
                times['rotateSelection'] = perf_counter()-start
                start = perf_counter()
                render_image(project_bot(second), assets=args.data/'assets')
                times['rotateRender'] = perf_counter()-start
                assert anchor.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
                assert not anchor.execute('PRAGMA foreign_key_check').fetchall()
                if args.held_rounds:
                    snapshots[version] = anchor.serialize()
            print(json.dumps(dict(label=label, version=version, rows=len(current['songs']),
                                  cards=len(first['displayActions']), timing=times),ensure_ascii=False),flush=True)
        if snapshots:
            samples = hot_materials(snapshots, args.held_rounds, args.data/'assets')
            print(json.dumps(dict(label=label, heldMaterials=samples),ensure_ascii=False),flush=True)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--worker']:
        measurement()
    else:
        parser=argparse.ArgumentParser(description=__doc__)
        for name in ('state','cases','data'):
            parser.add_argument('--'+name,type=Path,required=True)
        parser.add_argument('--held-rounds', type=int, default=0, choices=range(31))
        parser.add_argument('--at',type=datetime.fromisoformat,required=True)
        parser.add_argument('--labels',nargs='+',required=True)
        args = parser.parse_args()
        if args.at.utcoffset() is None:
            parser.error('decision time requires a timezone')
        benchmark(args)
