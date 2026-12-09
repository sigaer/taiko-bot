"""Explicit, retry-safe administration of durable practice evidence and old goals."""
import argparse
import json
from pathlib import Path
import time


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--userdata', required=True, type=Path)
    p.add_argument('--songs', required=True, type=Path)
    p.add_argument('--batch-root', required=True, type=Path)
    p.add_argument('--makina-root', required=True, type=Path)
    p.add_argument('--actors-file', type=Path, help='Private JSON array of authenticated actor identifiers')
    p.add_argument('--enroll-existing', action='store_true')
    p.add_argument('--apply', action='store_true', help='Default only previews; never sends QQ messages')
    args = p.parse_args(argv)
    from taiko_bot.makina.evidence_enrollment import existing
    from taiko_bot.makina.engine import GrowthEngine
    from taiko_bot.makina import evidence
    from taiko_bot.makina.ledger import Ledger
    from taiko_bot.makina.native import NativeReader
    from taiko_bot.makina.endpoint_recovery import standing
    from taiko_bot.makina.continuous_evidence import endpoint_attendance
    from taiko_bot.runtime.player.center.tinfo_provider import TinfoHostProvider
    from taiko_bot.runtime.player.center.taiko_db import get_taiko_db_connection
    db = args.makina_root / 'growth.sqlite3'
    report = dict(applied=args.apply)
    if args.enroll_existing:
        report['enrollment'] = existing(db, args.userdata, args.songs, apply=args.apply)
    if args.actors_file:
        actors = json.loads(args.actors_file.read_text())
        if not isinstance(actors, list) or any(not isinstance(a,str) for a in actors):
            raise ValueError('Invalid actor file')
        provider = TinfoHostProvider(connection_factory=get_taiko_db_connection, userdata_root=args.userdata)
        reader = NativeReader(provider,args.userdata,args.songs,args.batch_root,args.makina_root)
        engine = GrowthEngine(db)
        results = []
        for actor in dict.fromkeys(actors):
            with reader.grant(actor) as grant:
                now = int(time.time())
                with Ledger(db).snapshot() as conn:
                    targets = [dict(row) for row in conn.execute("SELECT * FROM practice_target WHERE player=? "
                        "AND status IN ('offered','accepted') AND baseline IS NOT NULL", (grant.player_id,))]
                    current = evidence.capture_many(grant,{json.loads(t['spec'])['chart'] for t in targets})
                    numerical, dated = 0, set()
                    for t in targets:
                        spec, base = json.loads(t['spec']), json.loads(t['baseline'])
                        numerical += standing(spec,base,current[spec['chart']],t['started_at'],now)
                        play = endpoint_attendance(base,current[spec['chart']],t['started_at'],now)
                        if play and play['reward_week'] is not None:
                            dated.add((spec['chart'],play['reward_week']))
                item = dict(active=len(targets), numerical_met=numerical, dated_chart_weeks=len(dated))
                if args.apply:
                    result = engine.execute(grant,now=now,validate=grant.verify,page_name='结算')
                    item['confirmed_chart_publications'] = result['settled']
                results.append(item)
        report['actors'] = results
    print(json.dumps(report,ensure_ascii=False,sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
