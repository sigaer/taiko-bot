"""Authorized public media outputs. No database credentials or player data enter this process."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from .catalog_auxiliary import BRANCH
from .catalog_daily import BASE, SONGS, V1, dump

REVISION = Path('/opt/taiko-da2/ese-published/revision')
FUMENS = Path('/run/taiko-daily/fumens')


def audio(batch, live):
    from taiko_bot.offline.ese_audio_sync import sync_audio_from_ese
    docs = {}
    result = sync_audio_from_ese(
        batch['source'][SONGS], mode='incremental', include_other=True, dry_run=not live,
        repository={'repo_path': str(BASE / 'ese'), 'revision': REVISION.read_text().strip()},
        manifest_sink=lambda manifest: docs.update({BRANCH: manifest}),
    )
    if not result['success']:
        raise RuntimeError('audio collection failed')
    stats = result['stats']
    print('ESE audio', stats, file=sys.stderr)
    for song in result['songs']:
        for failure in song['failed']:
            if failure['stage'] in {'source_precheck', 'mix_verify'}:
                print('ESE audio rejected', song['song_id'], failure['stage'], file=sys.stderr)
    print(dump({'parent': batch['parent'], 'updated': docs, 'failed': stats['failed_song_count']}))


def transfer(source, destination, live, update=False):
    cmd = ['ossutil', '-c', os.environ['TAIKO_DAILY_OSS']]
    if live:
        cmd += ['cp', '-f', str(source), destination]
        if update:
            cmd.append('-u')
    else:
        cmd += ['stat', destination]
    result = subprocess.run(cmd, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError('OSS mirror unavailable')
    print('OSS', 'published' if live else 'read only', destination, source.stat().st_size, file=sys.stderr)


def mirror(task, batch, live):
    name = {'song-mirror': SONGS, 'branch-mirror': BRANCH, 'v1-mirror': V1}[task]
    doc = batch['source'][name]
    if not doc or (name != SONGS and not doc.get('songs')):
        raise ValueError('empty catalog')
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / name
        path.write_text(dump(doc), encoding='utf-8')
        transfer(path, 'oss://sigaer/json/' + name, live)


def charts(live):
    for line in sys.stdin:
        relative = line.strip()
        if not re.fullmatch(r'(Kantan|Futsuu|Muzukashii|Oni|InnerOni)/[1-9][0-9]*\.png', relative):
            raise ValueError('unexpected chart path')
        path = FUMENS / relative
        if path.resolve() != path or not path.is_file():
            raise ValueError('no new chart')
        transfer(path, 'oss://sigaer/fumen/' + relative, live, update=True)


def main(task, *, live):
    os.environ['TAIKO_DAILY_OSS'] = str(Path(os.environ['CREDENTIALS_DIRECTORY']) / 'ossutil')
    if task == 'audio':
        audio(json.load(sys.stdin), live)
    elif task == 'chart-mirror':
        charts(live)
    else:
        mirror(task, json.load(sys.stdin), live)


if __name__ == '__main__':
    main(sys.argv[1], live=sys.argv[2:] == ['--publish'])
