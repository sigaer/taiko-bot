"""Materialize only catalog PNGs. The collector has no credentials and no live write access."""
import base64
from contextlib import redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from PIL import Image

from .catalog_daily import BASE, SONGS
from taiko_bot.offline.catalog_images import FOLDERS, backfill_images

EXISTING = Path('/run/taiko-daily/fumens')
ROOT = Path('/tmp/daily')
INSTALL = Path('/opt/taiko-da2/publisher/production/renderer')


def prepare(songs):
    root = ROOT / 'assets/fumens'
    (ROOT / 'assets/catalog_sources').mkdir(parents=True)
    (ROOT / 'assets/catalog_sources/ourtaiko').symlink_to(BASE / 'ourtaiko')
    (ROOT / 'taiko-forum').mkdir()
    (ROOT / 'taiko-forum/taiko_viewer').symlink_to(INSTALL)
    for folder in FOLDERS:
        target = root / folder
        target.mkdir(parents=True)
        for song in songs:
            name = f"{int(song['id'])}.png"
            src = EXISTING / folder / name
            if src.is_file():
                (target / name).symlink_to(src)
    return root


def download(songs):
    import requests
    from taiko_bot.offline import song_update_task as old
    from taiko_bot.offline.catalog_availability import WIKI_URL

    class WikiSession(requests.Session):
        def send(self, request, **kwargs):
            u = urlsplit(request.url)
            if u.scheme != 'https' or u.netloc not in {'file.taiko.wiki', 'cdn.wikiwiki.jp', 'i.imgur.com', 'taiko.wiki'}:
                raise ValueError('unexpected Wiki resource')
            return super().send(request, **kwargs)

    response = WikiSession().get(WIKI_URL, timeout=30)
    response.raise_for_status()
    wiki = response.json()
    ids = {int(s['id']) for s in songs}
    by_name = {str(no): int(song['id']) for song in songs
               for no in [*song.get('wiki_song_nos', []), song.get('songNo')] if no is not None}
    original = requests.Session
    try:
        requests.Session = WikiSession
        numeric = [item for item in wiki if str(item.get('songNo')).isdigit() and int(item['songNo']) in ids]
        old.download_missing_fumen_images(numeric)
        old.download_other_song_fumen_images(old._extract_other_db_songs(wiki), by_name)
    finally:
        requests.Session = original


def generate(songs):
    result = backfill_images(songs, root=ROOT, ese_root=BASE / 'ese')
    print('chart rendering:', len(result['generated']), 'created,', len(result['issues']), 'issues',
          file=sys.stderr)


def stream(songs, operation):
    root = prepare(songs)
    with redirect_stdout(StringIO()):
        operation(songs)
    for folder in FOLDERS:
        for path in (root / folder).glob('*.png'):
            if path.is_symlink() or not re.fullmatch('[1-9][0-9]*', path.stem):
                continue
            data = path.read_bytes()
            try:
                with Image.open(BytesIO(data)) as image:
                    image.verify()
            except (OSError, SyntaxError, ValueError):
                print('invalid image', path.name, file=sys.stderr)
                continue
            print(folder, path.stem, base64.b64encode(data).decode())


if __name__ == '__main__':
    stream(json.load(sys.stdin)['source'][SONGS], {'wiki': download, 'render': generate}[sys.argv[1]])
