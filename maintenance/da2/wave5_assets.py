"""Ephemeral publish step for one practice chart. Source ACLs stay untouched."""

from contextlib import contextmanager
import hashlib, os, pwd, tempfile
from pathlib import Path
from wave3 import require


@contextmanager
def sample(root):
    release = Path("/opt/taiko-da2/runtime/charts/ese").resolve()
    album = Path("07 Game Music/Naked Glow")
    user = pwd.getpwnam("taiko-viewer")
    with tempfile.TemporaryDirectory(dir=root) as trial:
        folder = Path(trial)
        (folder / album).mkdir(parents=True, mode=0o700)
        for p in (folder, folder / album.parent, folder / album):
            os.chown(p, 0, user.pw_gid)
            p.chmod(0o750)
        for name in ("Naked Glow.tja", "Naked Glow.ogg"):
            track = release / album / name
            require(
                track.resolve(strict=True) == track
                and track.is_file()
                and track.stat().st_size < 32 * 1024 * 1024
            )
            data = track.read_bytes()
            dest = folder / album / name
            dest.write_bytes(data)
            os.chown(dest, 0, user.pw_gid)
            dest.chmod(0o440)
            require(dest.read_bytes() == data)
            print("read-only sample", track.suffix, len(data), hashlib.sha256(data).hexdigest())
        yield folder
