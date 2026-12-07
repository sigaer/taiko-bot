"""Measure acknowledged R3 sheets and explicit rotations on a pinned native Publication.

Run with the memory QA wrapper. Each source revision has its own process and RAM-only
SQLite database. Only timings, section counts and encoded image sizes leave that process.
"""
import argparse
from contextlib import ExitStack
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch


def worker(args):
    sys.path.insert(0, str(args.arm))
    from taiko_store.publication import PublicationStore
    from taiko_store.reader import ScoreReadView
    from taiko_bot.portfolio import batch, policy
    from taiko_bot.portfolio.acceptance import digest
    from taiko_bot.portfolio.presentation import project_bot, project_held, render_image

    player, commit, _ = json.loads(args.cases.read_text())[args.label]
    store = PublicationStore(args.data / 'userdata', player, read_only=True)
    with store.shared():
        manifest = store._read_json(store.commits / (commit + '.json'))
        store._validate_manifest(manifest)
        assert manifest['commitId'] == commit
        view = ScoreReadView(store, manifest, store._lease_token)
        current = view.decoded()
        observed = view.file_times('current')['mtime']
    assert observed <= args.at.timestamp()
    fingerprint = digest(current)
    request = dict(root=str(args.state), player=player, publication=commit, fingerprint=fingerprint,
                   current=current, songs=str(args.data / 'songs'), observed_at=observed, policy=policy.R3)
    command = [sys.executable, '-I', '-B', str(args.arm / 'scripts/recommendation_pilot/r3_runtime_bench.py'),
               '--worker', args.at.isoformat()]
    result = subprocess.run(command, input=json.dumps(request), text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, check=True, timeout=840,
                            env=dict(os.environ, TAIKO_CENTER_ROOT=str(args.data), TAIKO_COMPUTE_ONLY='1'))
    material = json.loads(result.stdout)
    assets = args.data / 'assets'
    scratch = Path(os.environ['QA_RUN_TMPDIR'])
    ledger = batch.BatchStore(scratch / args.arm.name, player, makina_root=None)
    options = dict(sequence=manifest['sequence'], policy_version=policy.R3, material_key='pinned')
    connect = sqlite3.connect
    uri = 'file:r3-capacity?mode=memory&cache=shared'

    def forbid_rebuild():
        raise AssertionError('rotation recomputed frozen material')

    def ids(sheet):
        return [a['actionId'] for a in sheet['displayActions']]

    def draw(sheet):
        png = render_image(sheet, assets=assets)
        assert png.startswith(b'\x89PNG\r\n\x1a\n')
        return len(png)

    with ExitStack() as stack:
        db = connect(uri, uri=True)
        seed = connect(':memory:')
        stack.callback(db.close)
        stack.callback(seed.close)
        stack.enter_context(patch.object(batch.sqlite3, 'connect', lambda *a, **k: connect(uri, uri=True)))
        stack.enter_context(patch.object(batch, '_time', lambda: args.at.isoformat()))
        first = ledger.query(commit, fingerprint, current, lambda: material, **options)
        first_sheet = project_bot(first)
        receipt_ids = list(first_sheet.action_ids)
        ledger.deliver(first['batchId'], receipt_ids, record_sheet=True)
        db.backup(seed)
        print(json.dumps(ledger.held_sheet()), flush=True)
        old_receipt = json.loads(sys.stdin.readline())
        for line in sys.stdin:
            if line.strip() != 'measure':
                break
            seed.backup(db)
            t0 = perf_counter()
            held = ledger.held_sheet()
            t1 = perf_counter()
            held_bytes = draw(project_held(held, {}))
            t2 = perf_counter()
            assert ids(held) == receipt_ids
            start_fixed = perf_counter()
            fixed_bytes = draw(project_held(old_receipt, {}))
            fixed_png = perf_counter() - start_fixed
            start = perf_counter()
            previous = ledger.held_sheet()
            settlement_bytes = draw(project_held(previous, {}, settlement=True))
            settled = perf_counter()
            second = ledger.query(commit, fingerprint, current, forbid_rebuild, operation='rotate',
                                  previous_families=[a['family'] for a in previous['displayActions']], **options)
            selected = perf_counter()
            sheet = project_bot(second)
            rotated_bytes = draw(sheet)
            rendered = perf_counter()
            assert ids(ledger.held_sheet()) == receipt_ids
            send = perf_counter()
            ledger.deliver(second['batchId'], sheet.action_ids, record_sheet=True)
            ack = perf_counter() - send
            assert ids(ledger.held_sheet()) == list(sheet.action_ids)
            assert db.execute('PRAGMA integrity_check').fetchone() == ('ok',)
            assert not db.execute('PRAGMA foreign_key_check').fetchall()
            row = dict(rows=len(current['songs']), limit=(first.get('displayPolicy') or {}).get('limit', 4),
                       cards=[len(s.cards) for s in first_sheet.sections], rotated=[len(s.cards) for s in sheet.sections],
                       heldSql=t1-t0, held=t2-t0, settlement=settled-start, select=selected-settled,
                       newPng=rendered-selected, ack=ack, rotate=rendered-start+ack,
                       fixedReceiptPng=fixed_png, fixedReceiptCards=len(old_receipt['displayActions']),
                       fixedReceiptBytes=fixed_bytes, pngBytes=[held_bytes, settlement_bytes, rotated_bytes])
            print(json.dumps(row), flush=True)


def paired(args):
    with ExitStack() as stack:
        workers = {}
        old_receipt = None
        for name, root in [('base', args.base), ('candidate', args.candidate)]:
            if root is None:
                continue
            proc = subprocess.Popen([sys.executable, '-I', '-B', __file__, '--arm', str(root),
                                     '--label', args.label, '--at', args.at.isoformat(), '--state', str(args.state),
                                     '--cases', str(args.cases), '--data', str(args.data)],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            stack.callback(proc.kill)
            workers[name] = proc
            revision_receipt = json.loads(proc.stdout.readline())
            if name == 'base':
                old_receipt = revision_receipt
            proc.stdin.write(json.dumps(old_receipt) + '\n')
            # Finish warming this revision before starting another generator.
            proc.stdin.write('measure\n')
            proc.stdin.flush()
            if not proc.stdout.readline():
                raise RuntimeError('warmup failed: ' + name)
        for i in range(args.rounds):
            for name in (list(workers) if i % 2 else reversed(workers)):
                proc = workers[name]
                proc.stdin.write('measure\n')
                proc.stdin.flush()
                row = json.loads(proc.stdout.readline())
                print(json.dumps(dict(arm=name, label=args.label, round=i+1, **row), ensure_ascii=False), flush=True)
        for proc in workers.values():
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError('benchmark worker failed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('arm', 'base', 'candidate', 'cases', 'state', 'data'):
        parser.add_argument('--'+key, type=Path, required=key in ('cases', 'state', 'data'))
    parser.add_argument('--at', type=datetime.fromisoformat, required=True)
    parser.add_argument('--label', required=True)
    parser.add_argument('--rounds', type=int, choices=range(1, 31), default=12)
    args = parser.parse_args()
    if args.at.utcoffset() is None or not (args.arm or args.base):
        parser.error('a timezone and a source revision are required')
    (worker if args.arm else paired)(args)
