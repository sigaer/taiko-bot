"""Private calculation process; only parsed public material survives a request."""
import contextlib
import json
import os
from pathlib import Path
import sys
import traceback


def execute(request):
    request = dict(request)
    os.environ['TAIKO_COMPUTE_ONLY'] = '1'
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
    return material


def main():
    from .public_materials import PublicMaterials
    from .score_parallel import calculation_process
    # Set before the first NumPy import in this dedicated interpreter.
    os.environ['OPENBLAS_NUM_THREADS'] = '1'
    with PublicMaterials().activate(), calculation_process():
        if '--serve' not in sys.argv[1:]:
            json.dump(execute(json.load(sys.stdin)), sys.stdout, ensure_ascii=False,
                      allow_nan=False, separators=(',', ':'))
            return
        # Each execution owns its scores, profiles and predictions. No request or
        # result is stored in the public cache, and a failed worker is discarded.
        for line in sys.stdin:
            try:
                response = json.dumps(dict(ok=True, material=execute(json.loads(line))),
                                      ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            except Exception as error:
                # Stack locations and the exception type contain no score values.
                frames = ' > '.join(f'{Path(frame.filename).name}:{frame.lineno}:{frame.name}'
                                    for frame in traceback.extract_tb(error.__traceback__))
                print(f'Recommendation worker failed: {type(error).__name__} ({frames})', file=sys.stderr)
                print(json.dumps(dict(ok=False, error=type(error).__name__)), flush=True)
                return
            print(response, flush=True)
            del response, line


if __name__ == '__main__':
    main()
