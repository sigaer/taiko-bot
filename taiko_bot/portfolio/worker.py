"""One private pipe, one player, one isolated recommendation calculation."""
import contextlib
import json
import os
import sys


def main():
    request = json.load(sys.stdin)
    os.environ['TAIKO_COMPUTE_ONLY'] = '1'
    from pathlib import Path
    os.environ['TAIKO_CENTER_ROOT'] = str(Path(request['songs']).parent)
    with contextlib.redirect_stdout(sys.stderr):
        from . import policy
        version = request.pop('policy', policy.LEGACY)
        if version == policy.R3:
            from .r3_generator import generate
        elif version == policy.LEGACY:
            from .generator import generate
        else:
            raise ValueError('unknown recommendation policy')
        material = generate(**request)
    json.dump(material,sys.stdout,ensure_ascii=False,allow_nan=False,separators=(',',':'))


if __name__ == '__main__':
    main()
