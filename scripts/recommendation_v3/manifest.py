"""Package an offline candidate. Pin the printed hash separately after Owner Review."""
import argparse
from hashlib import sha256
import json
from pathlib import Path


def package(root, expires):
    files = {k: (root / f'{k}.json').read_bytes() for k in ('group', 'calibration')}
    data = {k: sha256(raw).hexdigest() for k, raw in files.items()}
    data.update(version='v3-manifest/1', split='v3-split', expires=expires,
                catalogHash=json.loads(files['group'])['catalogHash'])
    raw = json.dumps(data, sort_keys=True).encode()
    (root / 'manifest.json').write_bytes(raw)
    return sha256(raw).hexdigest()


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root', type=Path)
    cli.add_argument('expires', type=int)
    args = cli.parse_args()
    print(package(args.root, args.expires))
