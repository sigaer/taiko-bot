"""End-to-end empty Publication through the R3 worker, both Viewer contracts, ACK and practice."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from time import perf_counter, sleep, time

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'tests/makina'),str(ROOT/'packages/taiko-application/src')]


def run(public, material):
    from jsonschema import Draft202012Validator
    from experience import World, iso
    from taiko_bot.makina.service import sync_sheet_delivery, settle_for_sheet
    from taiko_bot.makina.held_progress import read
    from taiko_bot.portfolio import service
    from taiko_bot.portfolio.bot import PUBLIC_FILES
    from taiko_bot.portfolio.viewer_contract import detail
    from taiko_bot.portfolio.viewer_detail import project_detail, project_evidence_detail
    from taiko_bot.portfolio.presentation import project_bot, render_image

    tmp = Path(os.environ['QA_RUN_TMPDIR']) / 'synthetic'
    tmp.mkdir()
    os.environ['TAIKO_RECOMMENDATION_POLICY']='r3-v1'
    w=World(tmp,empty=True)
    fx=w.fx
    for name in PUBLIC_FILES:
        shutil.copyfile(public/'songs'/name,fx.songs/name)
    (fx.batches/'inputs').mkdir(parents=True)
    cfg=json.loads((material/'inputs/catalog.json').read_bytes())
    # Public parser and rhythm inputs only. The private producer descriptors remain outside the fixture.
    cfg['structureIndex']=str(material/'catalog-material.jsonl.gz')
    (fx.batches/'inputs/catalog.json').write_text(json.dumps(cfg))
    os.environ['TAIKO_MAKINA_STATE']=str(tmp/'makina')
    w.now=int(datetime.now(timezone.utc).timestamp())
    w.publish(w.now-60)
    start=perf_counter()
    b=service.query(fx.batches,fx.player,fx.publication,fx.current,fx.songs,w.now-60)
    cost={'coldWorkerAndFreeze':perf_counter()-start}
    rows=b['displayActions']
    assert len(rows)==4 and {a['kind'] for a in rows}=={'explore_chart'}
    start=perf_counter()
    assert len(render_image(project_bot(b),assets=public/'assets'))>1000
    cost['image']=perf_counter()-start
    ids=[a['actionId'] for a in rows]
    meta=dict(batchId=b['batchId'],sourcePublicationId=b['playerSnapshotId'],fingerprint=b['playerFingerprint'],
              evidenceRevision=b['evidenceRevision'],modelVersions=b['modelVersions'],record={})
    schema1=ROOT/'docs/recommendation-r22/viewer-bridge/recommendation-portfolio-action-v1.schema.json'
    schema2=ROOT/'docs/recommendation-r23/recommendation-portfolio-action-v2.schema.json'
    v1,v2=(Draft202012Validator(json.loads(p.read_bytes())) for p in (schema1,schema2))
    for a in rows:
        v1.validate(detail(b['batchId'],project_detail(a)))
        v2.validate(project_evidence_detail(a,meta))
    assert fx.store.held_sheet() is None
    w.now=int(time())+1
    sleep(max(0,w.now-time()))
    w.deliver()
    sync_sheet_delivery(fx.reader, fx.actor, fx.player, w.engine, w.now)
    for a in rows:
        w.rows.append(dict(song_no=int(a['chart_id'].split(':')[1]), level=a['course'],high_score=600000,
                           stage_cnt=1, clear_cnt=0,full_combo_cnt=0,dondaful_combo_cnt=0,best_score_rank=1,
                           update_datetime=iso(w.now+1)))
    w.now+=2
    sleep(max(0,w.now-time()))
    w.publish(w.now)
    start=perf_counter()
    service.query(fx.batches,fx.player,fx.publication,fx.current,fx.songs,w.now,operation='publication')
    cost['backgroundWorkerAndFreeze']=perf_counter()-start
    assert fx.store.held_sheet()['batchId']==b['batchId']
    settle_for_sheet(fx.reader,fx.actor,fx.player,w.engine,w.now)
    settle_for_sheet(fx.reader,fx.actor,fx.player,w.engine,w.now)
    with fx.reader.grant(fx.actor) as g:
        facts=read(g,w.path,b['batchId'],ids,w.now)
        assert [facts[k]['state'] for k in ids]==['achieved']*4
    with sqlite3.connect(w.path) as db:
        assert db.execute('pragma integrity_check').fetchall()==[('ok',)]
        assert not db.execute('pragma foreign_key_check').fetchall()
        slots=db.execute('select count(*) from weekly_reward_opportunity where slot is not null').fetchone()[0]
        assert 0<slots<=4
    start=perf_counter()
    next_batch=service.query(fx.batches,fx.player,fx.publication,fx.current,fx.songs,w.now,operation='rotate',
                             previous_families=[a['family'] for a in rows])
    cost['rotateSelection']=perf_counter()-start
    assert fx.store.held_sheet()['batchId']==b['batchId'] and next_batch['batchId']!=b['batchId']
    print(json.dumps(cost))
    print('validated generated sheets=1, viewer1=4, viewer2=4, achieved=4, reward slots=',slots)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('public',type=Path)
    cli.add_argument('material',type=Path)
    args=cli.parse_args()
    run(args.public,args.material)
