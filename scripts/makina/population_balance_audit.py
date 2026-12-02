"""R1.4 complete current-binding audit. Installed runtime, read-only production inputs.

Run ONLY with memory/run_dev.sh and /opt/taiko-bot/current/bin/python -I -B.
No source package overlay. Output contains aggregate artifacts only.
"""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import signal
import sys
from time import monotonic

# Only audit helpers enter sys.path; product imports remain the installed wheel.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from r14.common import (ZONE, NI, count, partition, distribution, binary, connection, principals,
    runtime_environment, install_write_fence, receipt_readonly, ro_sqlite, config_snapshot, write_json)
from r14 import activity, supply, ledger_audit

ROOT=Path(__file__).resolve().parents[2]


def run(args):
    env=runtime_environment()
    args.output.mkdir(parents=True,exist_ok=True)
    config=config_snapshot(ROOT)
    assert config['version']=='0.35.0' and all(f['equal'] for f in config['files'].values())
    assert len(config['shop'])==9 and config['shop_total']==2180
    install_write_fence(args.output)
    from taiko_bot.makina.native import NativeReader, NativeReadError
    from taiko_bot.makina.legacy_snapshot import snapshot
    from taiko_bot.runtime.player.center.tinfo_provider import TinfoHostProvider
    # Import before any private read to make missing runtime dependencies fail early.
    from taiko_bot.makina import candidates, adaptive
    started=datetime.now(ZONE); timer=monotonic()
    actors=principals()
    db=ro_sqlite(env['makina']/'growth.sqlite3')
    ledger,members,engaged=ledger_audit.audit(db,config['rules'],started,config)
    cat,known_songs=supply.catalog(env['songs'])
    stop=False
    def stopping(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGTERM,stopping); signal.signal(signal.SIGINT,stopping)
    seen=set(); resolved=set(); failures=Counter(); rows=[]; visited=0; resolved_principals=0
    stages=Counter()
    with receipt_readonly():
        for actor in actors:
            if stop or monotonic()-timer>args.max_seconds:
                break
            visited+=1
            try:
                provider=TinfoHostProvider(connection_factory=connection,userdata_root=env['userdata'])
                binding=provider.native_binding(actor)
                resolved_principals+=1; resolved.add(binding.player_id)
                if binding.player_id in seen:
                    failures['duplicate_verified_native_account']+=1
                    continue
                reader=NativeReader(provider,env['userdata'],env['songs'],env['batch'],env['makina'])
                stage='grant'
                with reader.grant(actor) as grant:
                    if grant.player_id!=binding.player_id:
                        raise NativeReadError('changed')
                    if grant.catalog_revision!=cat['revision']:
                        raise NativeReadError('catalog_changed')
                    stage='legacy_snapshot'; snap=snapshot(grant)
                    stage='activity'; act=activity.inspect(grant,started,known_songs)
                    stage='supply'; sup=supply.inspect(grant,db,config['rules'],started)
                    grant.verify()
                    # Only aggregate features retained. No principal, player, Publication, fingerprint, raw score rows.
                    feature=dict(metrics=snap['metrics'],coverage=snap['coverage'],courses=snap['courses'],
                        source=grant.source,issues=snap['issues'],activity=act,supply=sup,
                        makina=grant.player_id in members,engaged=grant.player_id in engaged)
                    charts=snap['metrics']['charts']
                    feature['size']='unknown' if charts is None else '<100' if charts<100 else '100-499' if charts<500 else '500-999' if charts<1000 else '1000+'
                # Commit observation only AFTER lease exit's final verification passes.
                rows.append(feature); seen.add(binding.player_id)
            except NativeReadError as e:
                failures['native_'+e.code]+=1
            except Exception as e:
                failures['read_error_'+type(e).__name__]+=1
                stages[locals().get('stage','binding')]+=1
            if visited%100==0:
                print(json.dumps(dict(visited_principals=visited,verified_native=count(len(rows)))),flush=True)
    db.close()
    finished=datetime.now(ZONE)
    metrics={key:distribution((r['metrics'][key] for r in rows if r['metrics'][key] is not None), population=len(rows)) for key in ('charts','songs','clear','fc','df')}
    coverage={key:partition(Counter(r['coverage'][key] for r in rows)) for key in metrics}
    legacy={}
    for m in config['legacy']:
        reached=sum(r['metrics'][m['metric']] is not None and r['metrics'][m['metric']]>=m['threshold'] for r in rows)
        legacy[m['id']]=dict(metric=m['metric'],threshold=m['threshold'],counts=binary(reached,len(rows)),
                            interpretation='yes=confirmed attainment lower bound; other=not confirmed, not failure')
    population=dict(schema='makina-r14-population-v1',start=started.isoformat(),end=finished.isoformat(),
        seconds=round(monotonic()-timer,2),baseline_head='e9b9912c206ba0609fc8fdd55905cfb0c0f19dc2',
        principal_snapshot_count=len(actors),visited_principals=visited,enumerated_principals=len(actors),
        complete_scan=visited==len(actors),stopped_by_signal=stop,time_budget_seconds=args.max_seconds,
        resolved_principals=count(resolved_principals),unique_resolved_native=count(len(resolved)),
        verified_readable_native=count(len(rows)),score_positive=binary(sum(r['metrics']['charts'] is not None for r in rows),len(rows)),
        failures=partition(failures),read_error_stages=partition(stages),metrics=metrics,coverage=coverage,
        sources=partition(Counter(r['source'] for r in rows)),size_strata=partition(Counter(r['size'] for r in rows)),
        courses={str(c):binary(sum(r['courses'].get(str(c),0)>0 for r in rows),len(rows)) for c in range(1,6)},
        legacy_thresholds=legacy,makina_population=ledger['missions']['population'],
        scope='current principal selections only; native account deduplicated; no alternate accounts or merged reads',
        limitations=['window census, not globally atomic bindings/Publication snapshot','opaque unavailable errors do not distinguish missing receipt/object without bypassing grant',
                    'no metric has completeness attestation','principal duplicates with failed grants may be retried; successful players count once'])
    # Conservative whole-table suppression avoids differencing intersecting tables.
    cross={}
    for label,fn in {
        'size_x_fc':lambda r:(r['size'],'fc_unknown' if r['metrics']['fc'] is None else 'fc<50' if r['metrics']['fc']<50 else 'fc50+'),
        'size_x_28d':lambda r:(r['size'],'visible_recent' if r['activity']['windows'][28]['days'] else 'unconfirmed'),
        'fc_x_supply':lambda r:('fc_unknown' if r['metrics']['fc'] is None else 'fc<50' if r['metrics']['fc']<50 else 'fc50+', 'candidates' if r['supply']['pool'] else 'none'),
        '28d_x_engaged':lambda r:('visible_recent' if r['activity']['windows'][28]['days'] else 'unconfirmed',r['engaged']),
    }.items():
        cells=Counter('|'.join(map(str,fn(r))) for r in rows)
        cross[label]=dict(denominator=len(rows),cells='SUPPRESSED (whole cross-table)' if any(v<10 for v in cells.values()) else dict(cells))
    population['cross_profiles']=cross
    write_json(args.output,'r1.4-config.json',config)
    write_json(args.output,'r1.4-population.json',population)
    cat['recommendation_supply']=supply.aggregate([r['supply'] for r in rows])
    write_json(args.output,'r1.4-catalog.json',cat)
    act_result=activity.aggregate([r['activity'] for r in rows]); act_result['makina']=ledger.pop('makina_activity')
    write_json(args.output,'r1.4-activity.json',act_result)
    ledger['achievements']['legacy_population_thresholds']=legacy
    for name,result in ledger.items():
        write_json(args.output,'r1.4-'+name+'.json',result)
    if visited==len(actors):
        from simulate_r14_population import model
        write_json(args.output,'r1.4-simulation.json',model(config,rows))
        from r14.disclosure import finalize
        finalize(args.output)
    print(json.dumps(dict(status='complete' if visited==len(actors) else 'incomplete',
                          principals=visited,readable_native=count(len(rows)),elapsed_seconds=round(monotonic()-timer,1))),flush=True)
    return 0 if visited==len(actors) else 2


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--max-seconds',type=int,default=10800)
    args=p.parse_args()
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        p.error('use installed python -I -B through existing run_dev.sh')
    if not 1<=args.max_seconds<=10800:
        p.error('analysis budget must be <=3h')
    try:
        return run(args)
    except Exception as e:
        # Class only; exceptions/tracebacks may contain private row/path/credential values.
        print(json.dumps(dict(status='failed',error_class=type(e).__name__)),flush=True)
        return 1

if __name__=='__main__':
    raise SystemExit(main())
