"""Private calculation process; only parsed public material survives a request."""
import contextlib
import gc
import json
import os
from pathlib import Path
import sys
import traceback


def _warm_public(root, songs):
    # Use the same revision-checked readers as prepare() and score_charts().
    # Never construct a synthetic player, join a cohort or write a pool.
    from . import r3_quality, r3_special  # noqa: F401 - import scoring dependencies in this worker
    from .catalog_material import load_material
    from .inputs import read, v2_dataset
    from .public_materials import read_json
    from .r3_quality_scores import metadata

    root, songs = Path(root), Path(songs)
    load_material(root, songs, read(root / 'inputs/catalog.json'))
    for filename in ('song_data.json', 'song_data_raw.json', 'rating_structured_with_ids.json'):
        read_json(songs / filename)
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        from taiko_bot.runtime.player.center.recommendation_support import score_prediction_support
        score_prediction_support.load_candidate_charts()
        score_prediction_support._chart_resolver(score_prediction_support.SCORELINE_PATH,
                                                 score_prediction_support.SONG_DATA_PATH)
    metadata(songs)
    v2_dataset(songs / 'constants_id_v2.csv')
    return True


def execute(request):
    request = dict(request)
    os.environ['TAIKO_COMPUTE_ONLY'] = '1'
    os.environ['TAIKO_CENTER_ROOT'] = str(Path(request['songs']).parent)
    with contextlib.redirect_stdout(sys.stderr):
        from . import policy
        version = request.pop('policy', policy.LEGACY)
        if version == policy.R3:
            from .r3_generator import generate
            if request.pop('public_only', False):
                return _warm_public(**request)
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
        # Large, acyclic JSON trees otherwise trigger repeated full-heap scans
        # in the middle of a prediction. Collect young cycles between requests.
        from . import policy
        thresholds = gc.get_threshold()
        # Each execution owns its scores, profiles and predictions. No request or
        # result is stored in the public cache, and a failed worker is discarded.
        for line in sys.stdin:
            try:
                request = json.loads(line)
                tuned = 'TAIKO_DA2_RUN_ID' in os.environ and request.get('policy') == policy.R3
                if tuned:
                    gc.set_threshold(50000, 20, 50)
                response = json.dumps(dict(ok=True, material=execute(request)),
                                      ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            except Exception as error:
                # Stack locations and the exception type contain no score values.
                frames = ' > '.join(f'{Path(frame.filename).name}:{frame.lineno}:{frame.name}'
                                    for frame in traceback.extract_tb(error.__traceback__))
                print(f'Recommendation worker failed: {type(error).__name__} ({frames})', file=sys.stderr)
                print(json.dumps(dict(ok=False, error=type(error).__name__)), flush=True)
                return
            print(response, flush=True)
            del request, response, line
            if tuned:
                gc.collect(1)
                gc.set_threshold(*thresholds)


if __name__ == '__main__':
    main()
