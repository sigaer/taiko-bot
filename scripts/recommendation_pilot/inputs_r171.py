"""Pin public calculator inputs outside business trees; never copy player data."""
from hashlib import sha256
import json
import os
from pathlib import Path

FILES = ('song_data.json', 'song_data_raw.json', 'rating_structured_with_ids.json',
         'song_score.json', 'taiko_goku_all_levels_stream.json', 'taiko_goku_onis.json')


def pin_inputs(center, destination):
    center, destination = Path(center).resolve(), Path(destination).resolve()
    if destination.is_relative_to(center):
        raise ValueError('Read-only replay inputs must be outside the business tree')
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    songs = destination/'songs'; songs.mkdir(mode=0o700)
    records = {}
    for name in FILES:
        source = center/'songs'/name
        if name == 'song_data_raw.json' and not source.exists():
            continue
        data = source.read_bytes()
        with os.fdopen(os.open(songs/name, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600), 'wb') as stream:
            stream.write(data)
        records[name] = dict(sha256=sha256(data).hexdigest(), bytes=len(data))
    return records


def verify_sources(center, manifest):
    for name, record in manifest.items():
        if sha256((Path(center)/'songs'/name).read_bytes()).hexdigest() != record['sha256']:
            raise ValueError('Public source advanced during replay: '+name)


def rebuild_private_scoreline(score_line, manifest):
    """Use the unmodified official builder only on the private public-input copy."""
    original = json.loads(score_line.UNIFIED_PATH.read_text())
    count, matched = score_line.rebuild_scoreline_dataset()
    data = score_line.UNIFIED_PATH.read_bytes()
    return dict(builder='official-Core-scoreline-dataset', rows=count, matched=matched,
        sourceSha256=manifest['taiko_goku_onis.json']['sha256'], derivedSha256=sha256(data).hexdigest(),
        semanticContentUnchanged=json.loads(data)==original,
        semantics='official automatic cache rebuild in private public-input copy; business files read-only')
