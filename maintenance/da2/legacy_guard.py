"""Reject access to legacy stores in private service tests."""

import os
from pathlib import Path


def guard(event, args):
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0]))
        blocked = (
            path.suffix in {".sqlite", ".sqlite3"}
            or path.is_relative_to("/home/sigaer/taiko")
            or ("userdata" in path.parts and path.suffix == ".json")
        )
    elif event == "socket.connect":
        target = args[1]
        blocked = target[1] == 3306 if isinstance(target, tuple) else "mysql" in str(target)
    else:
        blocked = event == "sqlite3.connect"
    if blocked:
        os._exit(79)
