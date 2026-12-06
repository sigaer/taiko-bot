"""Paired specialist ablation using verified immutable Publications and the frozen decision clock."""
import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from taiko_bot.portfolio import batch_selection, r3_generator, r3_special
from taiko_bot.portfolio.inputs import digest
from taiko_store.publication import PublicationStore
from taiko_store.reader import ScoreReadView


def measure(rows):
    active = batch_selection.select(rows, set())
    display = batch_selection.select_display(rows, dict(activeIds=[r['actionId'] for r in active], invalidated=[]))
    def label(r):
        return r['evidence']['details'].get('algorithm', 'deep')
    personalized = [r for r in rows if label(r) != 'public']
    return dict(candidates=len(rows), families=len({r['family'] for r in rows}),
                personalized=len(personalized), adequateFamilies=len({r['family'] for r in personalized}) >= 3,
                sources=dict(Counter(map(label, rows))), evidence=dict(Counter(r['evidence']['confidence'] for r in rows)),
                display=len(display), displaySources=dict(Counter(map(label, display))),
                displayAxes=dict(Counter(r['evidence']['details']['dimension'] for r in display)),
                displayPracticeHistory=dict(Counter(r['evidence']['details'].get('playState',
                    r['evidence']['details']['fit'].get('source', 'unknown')) for r in display)),
                displayExamples=[dict(title=r['title'], goal=r['goal'], course=r['course']) for r in display])


def run(args):
    os.environ.update(TAIKO_CENTER_ROOT=str(args.root), TAIKO_COMPUTE_ONLY='1')
    cases = json.loads(args.cases.read_text())
    result = {}
    for label, (account, commit, _) in cases.items():
        store = PublicationStore(args.root/'userdata', account, read_only=True)
        with store.shared():
            manifest = store._read_json(store.commits/(commit+'.json'))
            store._validate_manifest(manifest)
            assert manifest['commitId'] == commit
            view = ScoreReadView(store, manifest, store._lease_token)
            current, observed = view.decoded(), view.file_times('current')['mtime']
        data = r3_generator.prepare(args.state, account, commit, digest(current), current, args.root/'songs',
                                    observed, args.at)
        base = (data.snapshot, data.current, data.songs, data.index, data.profile,
                data.families, data.descriptor, data.ambiguous, data.deep)
        arms, families = {}, {}
        for name in r3_special.SOURCES:
            start = perf_counter()
            diagnostics = {}
            rows = r3_special.generate(*base, arm=name, diagnostics=diagnostics)
            elapsed = perf_counter() - start
            candidates = diagnostics.pop('qualifiedFamilies')
            families[name] = set().union(*candidates.values())
            arms[name] = dict(measure(rows), generationSeconds=round(elapsed, 4),
                              shortlisted=diagnostics['shortlisted'], qualified=diagnostics['qualified'],
                              qualifiedFamilies={source:len(group) for source,group in candidates.items()})
        result[label] = dict(arms=arms, distinctFamilies={p+'+'+q:len(families[p] & families[q])
                                    for p,q in [('S0','S1'), ('S0','S2'), ('S1','S2')]})
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        print(label, 'complete', flush=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    for key in ('root', 'state', 'cases', 'output'):
        cli.add_argument(key, type=Path)
    cli.add_argument('--at', type=datetime.fromisoformat, required=True)
    run(cli.parse_args())
