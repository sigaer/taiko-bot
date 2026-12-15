"""Install missing catalog images only, keeping all existing files untouched."""
import base64
import os
from pathlib import Path
import re
import sys
import tempfile

image_dir = Path('/run/taiko-daily/fumens')
pending = Path('/run/taiko-daily/packages/.fumens-pending')
added = 0
for line in sys.stdin.buffer:
    folder, sid, body = line.rstrip().split(b' ')
    if folder not in {b'Kantan', b'Futsuu', b'Muzukashii', b'Oni', b'InnerOni'} or not re.fullmatch(rb'[1-9][0-9]*', sid):
        raise ValueError('invalid chart path')
    target = image_dir / folder.decode() / (sid.decode() + '.png')
    if target.parent.resolve() != target.parent:
        raise ValueError('unexpected asset directory')
    with tempfile.NamedTemporaryFile(dir=target.parent) as img:
        img.write(base64.b64decode(body, validate=True))
        img.flush()
        os.fchmod(img.fileno(), 0o644)
        try:
            os.link(img.name, target)
            pending.touch()
            if sys.argv[1:] == ['wiki']:
                print(target.relative_to(image_dir))
            added += 1
        except FileExistsError:
            pass
print('new chart images:', added, file=sys.stderr)
