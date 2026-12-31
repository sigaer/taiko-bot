"""Refresh the compact national position index, independently of other jobs."""
import argparse
from datetime import datetime
import fcntl
import json
import logging
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

import requests

from taiko_bot.catalog_identity import canonical_song_id, load_identity_map
from taiko_bot.song_positions import GENRES, INDEX_NAME, MAX_INDEX_BYTES, load_index, validate_index
from .paths import root
from .wahlap_catalog import fetch_catalog as fetch_wahlap_catalog

LOGGER = logging.getLogger(__name__)


def build_index(live_rows, *, updated_at=None):
    """Use each Wahlap occurrence before the song catalog deduplicates IDs."""
    orders = {genre: {} for genre in GENRES.values()}
    for row in live_rows:
        sid, genre, order = row.get('id'), row.get('type'), row.get('sort')
        if type(sid) is not int or sid < 0 or genre not in orders:
            raise ValueError('Invalid live national song record')
        if isinstance(order, str) and order.isascii() and order.isdecimal():
            order = int(order)
        if type(order) is not int or order < 0:
            raise ValueError(f'Invalid Wahlap sort for {genre} id{sid}')
        if sid in orders[genre]:
            raise ValueError(f'Duplicate Wahlap song in {genre}: id{sid}')
        orders[genre][sid] = order

    categories = {}
    for genre, by_id in orders.items():
        if len(set(by_id.values())) != len(by_id):
            raise ValueError(f'Duplicate Wahlap sort in {genre}')
        categories[genre] = {'ordered': sorted(by_id, key=by_id.get), 'pending': []}
    payload = {'version': 1, 'updated_at': updated_at or datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(timespec='seconds'),
               'categories': categories}
    return validate_index(payload)


def _atomic_bytes(path, blob):
    name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.' + path.name + '.', suffix='.tmp', delete=False) as handle:
            name = handle.name
            handle.write(blob)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
        name = None
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if name is not None:
            Path(name).unlink(missing_ok=True)


def publish_index(path, payload):
    validate_index(payload)
    blob = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8') + b'\n'
    if len(blob) > MAX_INDEX_BYTES:
        raise ValueError('Position index exceeds size limit')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(path.suffix + '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.exists():
            # Do not replace an unreadable generation without an explicit repair.
            load_index(path)
            _atomic_bytes(path.with_suffix(path.suffix + '.previous'), path.read_bytes())
        _atomic_bytes(path, blob)
    return len(blob)


def position_snapshot(live_rows):
    if not isinstance(live_rows, list) or not 500 <= len({row['id'] for row in live_rows}) < 3000:
        raise ValueError('National listing incomplete; positions not published')
    payload = build_index(live_rows)
    if any(not category['ordered'] for category in payload['categories'].values()):
        raise ValueError('National category incomplete; positions not published')
    return payload


def refresh_positions(live_rows, *, output_path=None):
    payload = position_snapshot(live_rows)
    path = output_path or root() / 'songs' / INDEX_NAME
    size = publish_index(Path(path), payload)
    return {'songs': len({row['id'] for row in live_rows}), 'memberships': len(live_rows), 'bytes': size}


def refresh_positions_safely(live_rows, *, output_path=None):
    try:
        result = refresh_positions(live_rows, output_path=output_path)
        LOGGER.info('国行位置索引更新完成: songs=%d memberships=%d bytes=%d',
                    result['songs'], result['memberships'], result['bytes'])
        return result
    except Exception:
        LOGGER.exception('国行位置索引更新失败，保留上一份数据')
        return None


def main():
    parser = argparse.ArgumentParser(description='Refresh only the compact national song positions')
    parser.add_argument('--output', type=Path, default=root() / 'songs' / INDEX_NAME)
    args = parser.parse_args()
    # Same read-only listing used by the daily updater. Keep its token private.
    config = json.loads((root() / 'config.json').read_text(encoding='utf-8'))
    with requests.Session() as session:
        snapshot = fetch_wahlap_catalog(session.post, headers={'Authorization': config['cookie'],
                                       'Referer': 'https://servicewechat.com/wxeafab0667490cd23/21/page-frame.html'})
    catalog_path = root() / 'songs' / 'song_data.json'
    aliases = load_identity_map(catalog_path) if catalog_path.exists() else {}
    rows = [{**row, 'id': canonical_song_id(row['id'], aliases)} for row in snapshot['rows']]
    result = refresh_positions(rows, output_path=args.output)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
