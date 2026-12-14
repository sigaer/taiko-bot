"""Fail acceptance even for a caught attempt to reach legacy stores in this Python process."""
from collections import Counter
import os
from pathlib import Path
import sys


def guard():
    attempts = Counter()

    def audit(event, args):
        kind = None
        if event == 'sqlite3.connect':
            kind = 'sqlite'
        elif event == 'socket.connect' and isinstance(args[1], tuple):
            kind = 'network'
        elif event == 'open' and isinstance(args[0], (str, bytes, os.PathLike)):
            path = Path(os.fsdecode(args[0]))
            if path.suffix.lower() in {'.json', '.jsonl', '.sqlite3', '.sqlite', '.db'}:
                kind = 'file'
        if kind:
            attempts[kind] += 1
            raise PermissionError('legacy storage unavailable in PostgreSQL QA')

    sys.addaudithook(audit)
    return attempts
