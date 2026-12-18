"""Grant the sandbox UID read access only below the two published roots."""
import os
from pathlib import Path
import pwd
import struct

ACL = "system.posix_acl_access"
ENTRY = struct.Struct("<HHI")


def grant(path, uid):
    if path.is_symlink() or not (path.is_file() or path.is_dir()):
        raise ValueError(f"Unexpected chart entry {path}")
    raw = os.getxattr(path, ACL)
    entries = list(ENTRY.iter_unpack(raw[4:]))
    access = 5 if path.is_dir() else 4
    # Preserve owner, group, other, mask and all existing grants.
    if any(tag == 2 and user == uid for tag, _, user in entries):
        if (2, access, uid) not in entries:
            raise ValueError(f"Unexpected parser grant {path}")
        return
    if not any(tag == 16 and perm & access == access for tag, perm, _ in entries):
        raise ValueError(f"Insufficient ACL mask {path}")
    entries.append((2, access, uid))
    entries.sort(key=lambda item: (item[0], item[2]))
    os.setxattr(path, ACL, raw[:4] + b"".join(ENTRY.pack(*item) for item in entries))


if __name__ == "__main__":
    uid = pwd.getpwnam("taiko-tja-read").pw_uid
    for name in ("ese", "ourtaiko"):
        root = Path("/opt/taiko-da2/runtime/charts") / name
        grant(root, uid)
        for path in root.rglob("*"):
            grant(path, uid)
