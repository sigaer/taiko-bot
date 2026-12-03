"""Reproduce the Owner's PB and FLAG on their original catalog and score Publication."""
import argparse
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT), str(ROOT/'packages/taiko-application/src')]


def _slate(actions, charts):
    chosen, families = [], set()
    for action in actions:
        family = charts[action.chart_id].family
        if family not in families:
            families.add(family)
            chosen.append(action)
        if len(chosen) == 10:
            break
    return chosen


def run(args):
    from scripts.recommendation_pilot.evaluate_r172 import file_hash, install_readonly_guard
    from scripts.recommendation_pilot.real_owner_review import bootstrap, capture, digest
    from scripts.recommendation_pilot.portfolio_inputs import check, check_file, load, prepare
    from taiko_bot.portfolio.acceptance import review_rows
    from taiko_bot.portfolio.bot import catalog_stamp
    from taiko_bot.portfolio.contracts import plain
    from taiko_bot.portfolio.phase2_composer import module_rows

    output = args.output.resolve()
    if any(output.is_relative_to(path.resolve()) for path in
           (args.center, args.core_inputs, ROOT, args.owner.parent, args.baseline.parent)):
        raise ValueError('replay requires a separate private output')
    os.umask(0o077)
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    bootstrap(args.core_inputs, output)
    install_readonly_guard(output)
    from sakura_taiko_core import __version__ as score_core_version
    from taiko_bot.portfolio import flag, flag_fit, pb
    from taiko_bot.portfolio.catalog_structure import algorithm_revision, read_index
    from taiko_bot.portfolio.specialist_p2_profile import _v2_profile
    from taiko_bot.runtime.player.center.recommendation_support.taiko_domain_adapter import identity_inputs

    # Private working links to the sealed public inputs. No player data are copied.
    songs = output/'catalog'
    songs.mkdir()
    for src in (*sorted((args.core_inputs/'songs').glob('*.json')), args.v2_csv):
        (songs/src.name).symlink_to(src.resolve())
    receipt, archive = load(args.receipt), load(args.owner)
    check_file(args.owner, receipt['scope']['portfolioSHA256'])
    check(archive['principal'] == '2258735' and len(receipt['verdicts']) == 32 and
          set(receipt['verdicts'].values()) == {'ACCEPT'} and
          set(receipt['verdicts']) == {row['id'] for row in review_rows(archive)}, 'different accepted slate')
    manifest = dict(line.strip().split(maxsplit=1)[::-1] for line in
                    (args.baseline.parent/'SHA256SUMS').read_text().splitlines())
    check_file(args.baseline, manifest[args.baseline.name])
    check(catalog_stamp(songs) == archive['catalog_revision'], 'original catalog required')
    snapshot, store, meta, sources = prepare(args, load(args.baseline), datetime.now(timezone.utc), replay_songs=songs)
    check((meta['playerId'], snapshot.publication, snapshot.fingerprint, digest(meta['publication'])) ==
          (archive['principal'], archive['publication'], archive['fingerprint'], archive['publication_view']),
          'original authorized Publication required')
    current, _ = capture(store)
    charts = {c.chart_id: c for c in snapshot.charts}
    plain_pb, original = pb.generate(snapshot), flag.generate(snapshot)
    for result in (plain_pb, original):
        accepted = module_rows(archive, result.module)
        historical = _slate(result.candidates, charts)
        check([(c['chart_id'], g['kind'], g['target'], g['goal'], g['challenge']) for c,g in accepted] ==
              [(a.chart_id, a.kind, a.target, a.goal, a.challenge) for a in historical], 'baseline replay differs')
    header, index = read_index(args.index)
    check(header['catalogRevision'] == snapshot.catalog_revision and header['official'] == sources['official']
          and header['algorithm'] == algorithm_revision(), 'structure revision mismatch')
    defaults, _ = identity_inputs(songs/'song_data.json')
    axes, ratings, _, v2 = _v2_profile(current, args.v2_csv, snapshot.charts, defaults, set())
    ctx = flag_fit.prepare(snapshot, axes=axes, ratings=ratings, rating_v2=v2['ratingV2'], structures=index)
    adjusted = flag_fit.calibrate(replace(snapshot, context={'flag_fit': ctx}), original)
    calibrated = {a.chart_id:a for a in adjusted.candidates}

    def describe(actions):
        rows = []
        for a in actions:
            fit = flag_fit._classify(a, charts[a.chart_id], ctx)
            c = charts[a.chart_id]
            rows.append(dict(chart=c.chart_id, title=c.title, course=c.course, stars=c.stars,
                             kind=a.kind, target=a.target, scoreGap=a.target-c.current_pb, band=fit['band'],
                             readiness=a.evidence.b4['actionability']['readiness']))
        return dict(rows=rows, bands=Counter(r['band'] or 'ungraded' for r in rows),
                    stars=Counter(r['stars'] for r in rows), ready=sum(r['readiness']=='ready_now' for r in rows))
    old = describe(_slate(original.candidates, charts))
    new = describe(_slate(adjusted.candidates, charts))
    check(all((r['stars'], r['kind']) == (8, 'flag_ziya') for r in old['rows']), 'different baseline case')
    check(len(new['rows']) == 10 and new['bands']['Growth'] + new['bands']['Stretch'] >= 5 and
          new['bands']['Stretch'] <= 2 and new['ready'] >= 5, 'candidate fails challenge distribution')
    check(all(calibrated[a.chart_id].target == a.target for a in original.candidates if a.chart_id in calibrated),
          'an original FLAG threshold changed')
    candidates = []
    for result in (plain_pb, adjusted):
        for a in result.candidates:
            chart = charts[a.chart_id]
            candidates.append(dict(plain(a), title=chart.title, course=chart.course, stars=chart.stars, family=chart.family))
    after, after_meta = capture(store)
    check(after_meta == meta and digest(after) == snapshot.fingerprint and catalog_stamp(songs) == snapshot.catalog_revision,
          'replay inputs changed')
    material = dict(principal=meta['playerId'], publication=snapshot.publication, publication_view=digest(meta['publication']),
                    fingerprint=snapshot.fingerprint, catalog_revision=snapshot.catalog_revision,
                    cohort_revision=sources['local_revision'], agent_revision=sources['agent_revision'],
                    generatedAt=snapshot.as_of, scoreCoreVersion=score_core_version, candidatePool=candidates)
    comparison = dict(old=old, new=new, pool=plain(adjusted.diagnostics['challengeFit']),
                      playerRatingV2=v2['ratingV2'], unchangedThresholds=len(calibrated), acceptance='PENDING')
    for name,value in [('material', material), ('comparison', comparison)]:
        with (output/(name+'.json')).open('x') as out:
            json.dump(value,out,ensure_ascii=False,allow_nan=False)
    print(json.dumps(dict(old=old['bands'], new=new['bands'], oldStars=old['stars'], newStars=new['stars'],
                          ready=new['ready'], pool=comparison['pool'], PB=len(plain_pb.candidates),
                          checkedFLAG=len(calibrated), historicalReceipt=file_hash(args.receipt)),ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('center','core-inputs','baseline','prepared','predictions','r173','r172','owner','receipt',
                 'index','v2-csv','output'):
        parser.add_argument('--'+name, type=Path, required=True)
    run(parser.parse_args())
