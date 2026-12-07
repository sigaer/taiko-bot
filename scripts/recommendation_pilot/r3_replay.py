"""Paired, read-only Publication replay. Private case manifests and image sheets stay on the QA host."""
import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from unittest.mock import patch

ROOT = Path(os.environ.get('TAIKO_R3_REPLAY_SOURCE') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(ROOT))


def metrics(pool, shown, current, tiers):
    from taiko_bot.portfolio.outcomes import row_chart_id
    known = {row_chart_id(r) for r in current['songs']}
    result = {}
    for module in ('pb', 'flag', 'specialist', 'crown'):
        rows = [a for a in pool if a['module']==module]
        cards = [a for a in shown if a['module']==module]
        personal = [a for a in rows if a['kind']!='explore_chart']
        info = dict(personal=len(personal), pool=len(rows), shown=len(cards),
                    personalFamilies=len({a['family'] for a in personal}),
                    qualifiedFamilies=len({a['family'] for a in rows}),
                    kinds=dict(Counter(a['kind'] for a in cards)),
                    evidence=dict(Counter(a['evidence']['confidence'] for a in cards)),
                    tiers=dict(Counter(tiers.get(a['actionId']) or 'unclassified' for a in cards)),
                    observed=sum(a['chart_id'] in known for a in cards))
        if module in ('pb','flag'):
            info.update(targets=[a['target'] for a in cards],
                        gains=[a['target']-a['currentScore'] for a in cards])
        if module=='specialist':
            info['algorithms']=dict(Counter(a['evidence']['details'].get('algorithm','deep') for a in cards))
        result[module]=info
    return result


def replay(args):
    os.environ.update(TAIKO_CENTER_ROOT=str(args.data), TAIKO_COMPUTE_ONLY='1')
    from taiko_store.publication import PublicationStore
    from taiko_store.reader import ScoreReadView
    from taiko_bot.portfolio import batch_selection, generator
    from taiko_bot.portfolio.acceptance import digest
    from taiko_bot.portfolio.presentation import project_bot, render_image

    class DecisionClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return args.time.astimezone(tz)

    # Keep display allocation and baseline generator exactly as shipped for M0.
    for label, (account, commit, portrait) in json.loads(args.cases.read_bytes()).items():
        if args.labels and label not in args.labels:
            continue
        store = PublicationStore(args.userdata or args.data / 'userdata', account, read_only=True)
        with store.shared():
            manifest = store._read_json(store.commits / (commit + '.json'))
            store._validate_manifest(manifest)
            if manifest['commitId'] != commit:
                raise ValueError('case publication mismatch')
            view = ScoreReadView(store, manifest, store._lease_token)
            current = view.decoded()
            observed = view.file_times('current')['mtime']
        if observed > args.time.timestamp():
            raise ValueError('unavailable at decision time')
        inputs = (args.state, account, commit, digest(current), current, args.data / 'songs', observed)
        prepared = None
        for arm in args.arms:
            started = perf_counter()
            if arm == 'R3-M0':
                with patch.object(generator, 'datetime', DecisionClock):
                    material = generator.generate(*inputs)
            else:
                from taiko_bot.portfolio import r3_generator
                from taiko_bot.runtime.player.center.recommendation_support.score_line import published_scorelines
                with published_scorelines():
                    if prepared is None:
                        prepared = r3_generator.prepare(*inputs, args.time)
                    material = r3_generator.compose(prepared, arm)
            elapsed = perf_counter() - started
            pool = material['candidatePool']
            if arm == 'R3-M3':
                from taiko_bot.portfolio.policy import current_evidence
                pool, _ = current_evidence(pool, args.time.isoformat())
            active = batch_selection.select(pool, set())
            state = dict(activeIds=[a['actionId'] for a in active], invalidated=[])
            if arm == 'R3-M3':
                state['policyVersion'] = material['policyVersion']
                if 'displayPolicy' in material:
                    state['displayPolicy'] = material['displayPolicy']
            shown = batch_selection.select_display(pool, state)
            if arm=='R3-M3':
                assert all(a['target'] >= 760000 for a in pool if a['module'] in ('pb','flag'))
                assert all(a['chart_id'] in prepared.index for a in pool)
            assert len({r['family'] for r in shown}) == len(shown)
            selection = dict(displayActions=shown)
            if 'displayPolicy' in state:
                selection['displayPolicy'] = state['displayPolicy']
            image = render_image(project_bot(selection), assets=args.data / 'assets')
            dest = args.out / arm
            dest.mkdir(parents=True, exist_ok=True, mode=0o700)
            (dest / (label + '.png')).write_bytes(image)
            if args.review_projection and arm == 'R3-M3':
                frozen_dir = args.out / 'render-inputs'
                frozen_dir.mkdir(mode=0o700, exist_ok=True)
                (frozen_dir / (label+'.json')).write_text(json.dumps(selection, ensure_ascii=False))
            def count(rows):
                return dict(Counter(a['module'] for a in rows))
            def summary(a):
                return {k:a.get(k) for k in ('module','kind','goal','family','title','course','stars','currentScore','target','challenge')}
            tiers = getattr(batch_selection, 'visible_tiers', lambda rows: {})(shown)
            checks={}
            if arm=='R3-M3':
                from scripts.recommendation_pilot.r3_checks import validate
                checks = validate(prepared, pool, shown, tiers, batch_selection.readiness)
            if arm == 'R3-M3' and args.pb_audit:
                from scripts.recommendation_pilot.r3_pb_audit import trace
                audit_dir = args.out / 'pb-audit'
                audit_dir.mkdir(mode=0o700, exist_ok=True)
                rows = trace(prepared, pool, shown)
                (audit_dir / (label+'.json')).write_text(json.dumps(rows, ensure_ascii=False, indent=2))
            prior = {a['family'] for a in shown}
            rotated = batch_selection.select_display(pool, dict(state, displayIds=[a['actionId'] for a in shown],
                                                                  lastShown={family:1 for family in prior}))
            assert len({a['family'] for a in rotated}) == len(rotated)
            public = {'checked':checks, 'modules':metrics(pool,shown,current,tiers), 'repeatFamilies':len(prior & {a['family'] for a in rotated}),
                      'portrait':portrait, 'elapsed':elapsed, 'pool':count(pool), 'active':count(active),
                      'families':{m:len({a['family'] for a in pool if a['module']==m}) for m in ('pb','flag','specialist','crown')},
                      'shown':count(shown), 'tiers':dict(Counter(tiers.values())),
                      'examples':[summary(a) for a in shown], 'catalog':material['catalogRevision'],
                      'fingerprint':digest(current),'decision':args.time.isoformat(),
                      'diagnostics':material.get('r3Diagnostics',{}),
                      'readyInA':sum(tiers.get(a['actionId'])=='A' and batch_selection.readiness(a)=='ready_now' for a in shown)}
            if 'displayPolicy' in state:
                public['displayPolicy'] = state['displayPolicy']
                four = batch_selection.select_display(pool, dict(state, displayPolicy=dict(state['displayPolicy'], limit=4)))
                public['firstFourStable'] = {
                    m: [a['actionId'] for a in four if a['module']==m] ==
                       [a['actionId'] for a in shown if a['module']==m][:4]
                    for m in ('pb','flag','specialist','crown')}
            (dest / (label+'.json')).write_text(json.dumps(public,ensure_ascii=False,indent=2))
            print(label, arm, count(shown), round(elapsed,2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('cases','state','data','out'):
        parser.add_argument('--'+key, required=True, type=Path)
    parser.add_argument('--review-projection', action='store_true', help='freeze private render inputs for image verification')
    parser.add_argument('--userdata', type=Path, help='existing plain Publication root when public inputs are frozen separately')
    parser.add_argument('--pb-audit', action='store_true', help='write private per-chart PB decisions')
    parser.add_argument('--labels', nargs='*')
    parser.add_argument('--time',required=True,type=datetime.fromisoformat)
    parser.add_argument('--arms', nargs='+', choices=tuple('R3-M'+str(i) for i in range(4)), required=True)
    args=parser.parse_args()
    if args.time.utcoffset() is None:
        parser.error('decision time requires a UTC offset')
    replay(args)
