"""Recover enrolled native practice on a newer committed score. No messaging."""
from collections import Counter
import json
import os
from pathlib import Path
import time

from da2 import catalog, runtime
from da2.ops.resident import check_identity
from taiko_bot.makina.engine import GrowthEngine
from taiko_bot.makina.native import NativeReader
from taiko_bot.makina import growth_sync
from taiko_bot.runtime.player.center.tinfo_provider import TinfoHostProvider


def materialize_catalog(root):
    """Refresh the practice engine's song metadata from the new catalog core."""
    target = Path(root) / "songs" / "song_data.json"
    data = json.dumps(catalog.read("song_data.json"), ensure_ascii=False,
                      separators=(",", ":")).encode("utf-8")
    if target.exists() and target.read_bytes() == data:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name("." + target.name + ".tmp")
    temporary.write_bytes(data)
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)
    return target


def planned():
    with runtime.session('growth',readonly=True) as cur:
        cur.execute('SELECT player,version FROM growth.practice_sync_cursor WHERE run_id=%s',(runtime.run_id(),))
        cursors={key:json.loads(version) for key,version in cur}
    with runtime.session('score',readonly=True) as cur:
        cur.execute('''SELECT h.source_id,h.sequence,h.commit_id FROM score.business_head h
            WHERE h.run_id=%s AND h.source_id=ANY(%s)
            AND NOT EXISTS (SELECT FROM score.current_seal s WHERE s.run_id=h.run_id AND s.source_id=h.source_id)''',
            (runtime.run_id(),list(cursors)))
        pending={player:(seq,commit) for player,seq,commit in cur
                 if seq>cursors[player][0]['sequence']}
    with runtime.session('principal',readonly=True) as cur:
        cur.execute('''SELECT b.id,b.qq FROM principal.bind b
            LEFT JOIN principal.taiko_bind_identity_state s ON s.run_id=b.run_id AND s.identity_key=b.qq
            WHERE b.run_id=%s AND b.id=ANY(%s) AND b.is_current=1 AND b.source IN ('wahlap','hiroba')
            AND coalesce(s.current_virtual,0)=0''',(runtime.run_id(),list(pending)))
        actors=cur.fetchall()
    counts=Counter(player for player,_ in actors)
    for player in pending:
        actor=next((a for key,a in actors if key==player),None) if counts[player]==1 else None
        yield player,actor,pending[player],cursors[player]


def recover(reader,engine,player,actor,head,prior):
    if not actor:
        return 'unconfirmed'
    with reader.grant(actor) as grant:
        if (grant.player_id!=player or (grant.sequence,grant.publication_id)!=head
            or grant.binding_observation!=prior[1] or grant.source!=prior[0]['source']):
            return 'unconfirmed'
        with engine.ledger.snapshot() as tx:
            current=growth_sync.cursor(tx,player)
            if not current or json.loads(current['version'])!=prior:
                return 'superseded'
        grant.verify()
        engine.execute(grant,now=int(time.time()),validate=grant.verify,page_name='结算')
        return 'synchronized'


def main():
    check_identity('bot')
    root=Path(os.environ['TAIKO_CENTER_ROOT'])
    materialize_catalog(root)
    provider=TinfoHostProvider(connection_factory=None,userdata_root=root/'userdata')
    reader=NativeReader(provider,root/'userdata',root/'songs',os.environ['TAIKO_R21_STATE'],os.environ['TAIKO_MAKINA_STATE'])
    engine=GrowthEngine(root/'growth.sqlite3')
    results=Counter()
    for task in planned():
        try:
            results[recover(reader,engine,*task)]+=1
        except Exception as exc:
            import traceback
            print(type(exc).__name__,[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-6:]])
            results['deferred']+=1
    print('practice',sum(results.values()),dict(results))
    if results['deferred']:
        raise SystemExit(1)


if __name__=='__main__':
    main()
