"""Collect a complete OurTaiko snapshot separately from the credentialed PG writer."""
import json
import sys
import logging

from da2 import ourtaiko, runtime
from taiko_bot.offline.ourtaiko_catalog import fetch_charts, merge_catalog


def collect():
    import requests
    from urllib.parse import urlsplit

    class OfficialSession(requests.Session):
        def send(self, request, **kwargs):
            url = urlsplit(request.url)
            if url.scheme != 'https' or url.netloc != 'database.ourtaiko.org' or not url.path.startswith('/api/v1/'):
                raise ValueError('unexpected API target')
            return super().send(request, **kwargs)
    requests.sessions.Session = OfficialSession
    logging.disable(logging.CRITICAL)
    _, body = ourtaiko.encode(fetch_charts())
    print(body)


def stage():
    raw = sys.stdin.buffer.read(64*1024*1024+1)
    if not 1 <= len(raw) <= 64*1024*1024:
        raise ValueError('missing API snapshot')
    charts = json.loads(raw)
    run = runtime.run_id()
    with runtime.session('catalog') as cur:
        cur.execute('SELECT digest,jsonb_array_length(charts) FROM catalog.ourtaiko_input WHERE run_id=%s ORDER BY fetched_at DESC LIMIT 1',(run,))
        previous, count = cur.fetchone()
        if len(charts) < count:
            raise ValueError('catalog shrink requires reconciliation')
        digest = ourtaiko.stage(cur,run,charts)
    print('OurTaiko API',len(charts),'same input',previous==digest)
    publish(digest,charts)


def publish(digest,charts):
    from taiko_bot.offline.fingerprint import growth_digest, artifact_identity
    with runtime.session('catalog') as cur:
        cur.execute('SELECT revision FROM catalog.release WHERE run_id=%s',(runtime.run_id(),))
        revision,=cur.fetchone()
        run=runtime.run_id()
        candidates=[]
        sizes=[]
        for name in ('song_data.json','song_data_raw.json'):
            cur.execute('SELECT attributes FROM catalog.item WHERE run_id=%s AND name=%s ORDER BY ordinal',(run,name))
            original = [r[0] for r in cur]
            merged, mapping, report = merge_catalog(original,charts)
            print(name,'rows',len(merged),'mapped',len(mapping),'issues',len(report['issues']),
                  'added',report['added'],'changed',sum(a!=b for a,b in zip(original,merged)))

            if report['issues'] or len(mapping)!=len(charts):
                raise ValueError('ambiguous official IDs')
            # Historical field differences are not license to overwrite maintained rows.
            candidates.append(original+merged[len(original):])
            sizes.append(len(original))
        if sizes[0]!=sizes[1] or candidates[0][sizes[0]:]!=candidates[1][sizes[1]:]:
            raise ValueError('inconsistent append')
        if len(candidates[0])==sizes[0]:
            print('current catalog retained; no new IDs')
            cur.execute('SELECT catalog.append_chart_registry()')
            print('registered charts',cur.fetchone()[0])
            return
        docs=[json.dumps(c,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode() for c in candidates]
        def read(label):
            name=label.split('/')[-1]
            if name=='song_data.json':
                return docs[0]
            cur.execute('SELECT original_bytes FROM catalog.dataset WHERE run_id=%s AND name=%s',(run,name))
            return bytes(cur.fetchone()[0])
        growth=growth_digest(artifact_identity(),read)
        cur.execute('SELECT catalog.publish_songs(%s,%s,%s,%s,%s)',(digest,revision,*docs,growth))
        print('added',cur.fetchone()[0])
        cur.execute('SELECT catalog.append_chart_registry()')
        print('registered charts',cur.fetchone()[0])


if __name__=='__main__':
    if sys.argv[1:]==['fetch']:
        collect()
    elif sys.argv[1:]==['stage']:
        stage()
    else:
        raise SystemExit(64)
