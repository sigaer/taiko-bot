"""Stage a private rhythm bundle for a complete primary index. Never edit live inputs."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from taiko_bot.portfolio.catalog_material import compatible_rhythm, read_complete
from taiko_bot.portfolio.catalog_projection import charts_for
from taiko_bot.portfolio.catalog_structure import algorithm_revision, encode
from taiko_bot.portfolio.inputs import read, revision
from taiko_bot.recommendation_pilot.rhythm_features_r19 import RHYTHM_FEATURES, extract


def mapped_bytes(row, tja, assets):
    relative = Path(row['path'])
    if not row['path'] or relative.is_absolute() or '..' in relative.parts:
        raise ValueError('invalid mapped chart path')
    path = (tja / relative).resolve()
    if not path.is_relative_to(tja):
        raise ValueError('chart outside source root')
    if not path.is_file() and re.fullmatch(r'[0-9a-f]{32}/[0-9a-f]{64}\.tja', relative.as_posix()):
        path = (assets / relative).resolve()
        if not path.is_relative_to(assets):
            raise ValueError('chart outside asset root')
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    if digest != row['sourceHash'] or (re.fullmatch('[0-9a-f]{64}', relative.stem) and relative.stem != digest):
        raise ValueError('stale chart source')
    return raw


def compact(row, raw):
    result = extract(raw, row['id'], row['notes'], row['stars'])
    if result['canonicalChartId'] != row['id'] or result['sourceHash'] != row['sourceHash']:
        raise ValueError('unbound rhythm extraction')
    eligible = result['extractionStatus'] == 'successful'
    bpm = max((event['bpm'] for event in result.get('events', ())), default=None)
    if eligible and (result['status'] != 'available' or result['noteCount'] != row['notes']
                     or set(result['features']) != set(RHYTHM_FEATURES) or not bpm or bpm <= 0):
        raise ValueError('incomplete rhythm extraction')
    keys = ('canonicalChartId', 'status', 'extractionStatus', 'reason', 'sourceHash', 'groups',
            'summary', 'noteCount', 'measureCount', 'features', 'exactSubdivisionCounts')
    return dict({key: result[key] for key in keys if key in result}, eligibleForProfile=eligible, maxBPM=bpm)


def validate_projection(header, rows, charts):
    ordered = sorted(charts, key=lambda c: (c['song'], c['course']))
    if header['algorithm'] != algorithm_revision():
        raise ValueError('primary algorithm mismatch')
    if (not ordered or len(rows) != len(ordered) or sha256(encode(ordered)).hexdigest() != header['offeredHash']
            or any(any(rows[c['id']][k] != v for k, v in c.items()) for c in ordered)):
        raise ValueError('primary chart projection mismatch')


def rebuild(state, songs, tja, assets, output):
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    primary = state / 'catalog-material.jsonl.gz'
    config_path = state / 'inputs/catalog.json'
    original = config_path.read_bytes()
    snapshot = revision(songs)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / 'bundle'
        stage.mkdir(mode=0o700)
        index = stage / 'structure.jsonl.gz'
        shutil.copyfile(primary, index)
        header, rows = read_complete(index)
        charts = charts_for(read(songs / 'song_data.json'), read(songs / 'song_data_raw.json'))
        validate_projection(header, rows, charts)
        tja, assets = tja.resolve(), assets.resolve()
        results = {cid: compact(row, mapped_bytes(row, tja, assets)) for cid, row in rows.items()}
        stats = Counter(r['extractionStatus'] for r in results.values())
        rhythm = stage / 'rhythm.json'
        rhythm.write_bytes(encode(dict(catalogRevision=header['catalogRevision'], charts=results)))
        loaded = compatible_rhythm(dict(rhythm=rhythm), header, rows, header, rows)
        scorable = sum(item['eligibleForProfile'] for cid, item in loaded.items()
                       if rows[cid]['course'] in (4, 5))
        if not scorable or loaded.keys() != rows.keys():
            raise ValueError('incomplete rhythm bundle')
        config = dict(json.loads(original), structureIndex=str(output / index.name), rhythm=str(output / rhythm.name))
        (stage / 'catalog.json').write_bytes(encode(config))
        (stage / 'previous-catalog.json').write_bytes(original)
        if (revision(songs) != snapshot or config_path.read_bytes() != original
                or primary.read_bytes() != index.read_bytes()):
            raise ValueError('inputs changed during rebuild')
        stage.rename(output)
    return dict(algorithm=header['algorithm'], catalogRevision=header['catalogRevision'],
                statuses=dict(stats), eligibleOniAndEdit=scorable)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('state', 'songs', 'tja', 'assets', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    print(json.dumps(rebuild(**vars(parser.parse_args()))))


if __name__ == '__main__':
    main()
