"""Check the published single-player previews against the daily catalog snapshot."""
import json
import os
from pathlib import Path
import stat
import sys

from PIL import Image

from taiko_bot.offline.catalog_chart_policy import is_double_song
from taiko_bot.offline.catalog_images import FOLDERS
from taiko_bot.offline.ourtaiko_catalog import positive_id


def expected_images(root, songs):
    for song in songs:
        if not song.get('tja_path') or is_double_song(song):
            continue
        sid = positive_id(song['id'])
        if not sid:
            raise ValueError('Invalid catalog song id')
        for course, folder in enumerate(FOLDERS, 1):
            if positive_id(song.get(f'level_{course}')):
                yield root / folder / f'{sid}.png'


def check_image(path, repair):
    # Directories are owned by the publisher. Never follow a link or change
    # permissions on an inode shared with a different file.
    if path.parent.resolve() != path.parent:
        raise ValueError('unexpected asset directory')
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('unexpected asset type')
    if repair and info.st_mode & stat.S_IROTH:
        return False
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 8 < info.st_size <= 16 * 1024 * 1024:
            raise ValueError('invalid chart size or type')
        if not repair:
            # Decode headers and check PNG chunk integrity only as the read-only Viewer.
            with Image.open(stream, formats=('PNG', 'WEBP')) as image:
                image.verify()
            return False
        header = stream.read(12)
        # Some historical Wiki files contain WebP despite the .png suffix.
        if not (header.startswith(b'\x89PNG\r\n\x1a\n') or
                (header[:4] == b'RIFF' and header[8:] == b'WEBP')):
            raise ValueError('invalid chart image header')
        if info.st_uid != os.geteuid() or info.st_nlink != 1:
            raise ValueError('unsafe asset owner or link count')
        os.fchmod(fd, 0o644)
        return True


def audit(root, songs, *, repair):
    checked = fixed = failed = 0
    for path in expected_images(root, songs):
        checked += 1
        try:
            fixed += check_image(path, repair)
        except FileNotFoundError:
            if repair:  # Wiki and TJA backfill run next.
                continue
            failed += 1
            print('missing chart:', path.relative_to(root), file=sys.stderr)
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
            failed += 1
            print('chart access:', path.relative_to(root), error, file=sys.stderr)
    print('chart permissions' if repair else 'Viewer chart check', checked, 'expected,',
          fixed, 'repaired,', failed, 'failed', file=sys.stderr)
    return checked > 0 and not failed


if __name__ == '__main__':
    mode, = sys.argv[1:]
    if mode not in ('repair', 'verify'):
        raise SystemExit(64)
    songs = json.load(sys.stdin)['source']['song_data.json']
    if not audit(Path('/run/taiko-daily/fumens'), songs, repair=mode == 'repair'):
        raise SystemExit(1)
