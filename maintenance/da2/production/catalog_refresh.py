"""Separate authorized Wahlap, public downloads and the networkless PG publisher."""
import json
import logging
import os
import sys
from pathlib import Path

from da2 import ourtaiko, runtime


def wiki_json(url):
    import requests

    try:
        response = requests.get(url, timeout=(5, 30))
        response.raise_for_status()
    except requests.RequestException:
        proxy = os.getenv("MIHOMO_PROXY")
        if not proxy:
            raise
        response = requests.get(url, timeout=(5, 30), proxies={"https": proxy})
        response.raise_for_status()
    return response.json()


def fetch_public():
    import requests
    from taiko_bot.offline.ourtaiko_catalog import fetch_charts
    from taiko_bot.offline.song_tja_mapping import (
        DEFAULT_MAPPING_URL, _download_mapping, normalize_song_tja_mapping,
    )
    from taiko_bot.offline.catalog_availability import WIKI_URL
    from urllib.parse import urlsplit

    class OfficialSession(requests.Session):
        def send(self, request, **kwargs):
            url = urlsplit(request.url)
            if url.scheme != 'https' or url.netloc != 'database.ourtaiko.org' or not url.path.startswith('/api/v1/'):
                raise ValueError('unexpected API target')
            return super().send(request, **kwargs)

    def wiki():
        rows = wiki_json(WIKI_URL)
        if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
            raise ValueError('invalid Wiki catalog')
        return rows

    def charts():
        prior = requests.sessions.Session
        requests.sessions.Session = OfficialSession
        try:
            return fetch_charts()
        finally:
            requests.sessions.Session = prior

    return collect(dict(charts=charts, wiki=wiki,
                        mapping=lambda: normalize_song_tja_mapping(_download_mapping(DEFAULT_MAPPING_URL, 30))))


def fetch_official():
    import requests
    from da2 import wahlap
    from taiko_bot.offline.wahlap_catalog import fetch_catalog
    from taiko_bot.services.title_catalog import fetch_title_catalog_items, normalize_title_authorization

    try:
        with runtime.session('score', readonly=True) as cur:
            token = wahlap.active_login(cur)
    except wahlap.UpstreamError:
        print("Wahlap login expired; retaining national data and rebuilding links from confirmed titles", file=sys.stderr)
        return {}
    headers = {'Authorization': normalize_title_authorization(token), 'Content-Type': 'application/json',
               'Referer': 'https://servicewechat.com/wxeafab0667490cd23/21/page-frame.html'}
    return collect(dict(wahlap=lambda: fetch_catalog(requests.post, headers=headers),
                        titles=lambda: fetch_title_catalog_items(token=token)))


def collect(tasks):
    data = {}
    for name, run in tasks.items():
        try:
            result = run()
            if not result:
                raise ValueError('empty public result')
            data[name] = result
        except Exception as error:
            print(name, 'refresh failed, retaining PG data:', type(error).__name__, file=sys.stderr)
    return data


def stage():
    from da2.catalog_daily import publish
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    inputs = {}
    for line in sys.stdin:
        inputs.update(json.loads(line))
    charts = inputs.pop('charts', None)
    run = runtime.run_id()
    with runtime.session('catalog') as cur:
        cur.execute('SELECT digest,jsonb_array_length(charts) FROM da2_catalog.ourtaiko_input WHERE run_id=%s ORDER BY fetched_at DESC LIMIT 1',(run,))
        previous, count = cur.fetchone()
        if charts and len(charts) >= count:
            digest = ourtaiko.stage(cur, run, charts)
        else:
            digest = previous
            print('OurTaiko unavailable or incomplete, reusing the last complete PG input')
    if digest == previous:
        charts = ourtaiko.read(previous)
    publish(inputs, charts)


if __name__=='__main__':
    if sys.argv[1:] == ['fetch-donda']:
        from da2.catalog_donda import URL
        print(json.dumps(wiki_json(URL), ensure_ascii=False, allow_nan=False))
    elif sys.argv[1:] == ['stage-donda']:
        from da2.catalog_donda import publish
        publish(json.load(sys.stdin))
    elif sys.argv[1:] == ['stage']:
        stage()
    else:
        if sys.argv[1] == "fetch":
            logging.disable(logging.CRITICAL)
        data = {'fetch': fetch_public, 'official': fetch_official}[sys.argv[1]]()
        print(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')))
