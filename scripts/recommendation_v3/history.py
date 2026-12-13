"""Read verified historical objects only. Never instantiate a recovering writer."""
from hashlib import sha256
import json
from pathlib import Path
import re

from taiko_bot.catalog_identity import normalize_score_payload
from taiko_bot.recommendation_v3.artifacts import cohort_member
from taiko_bot.recommendation_v3.history import reconstruct


def stream(directory, aliases, end):
    manifest = json.loads((directory / 'committed.json').read_bytes())
    if manifest['identity'] != directory.name:
        raise ValueError('mismatched account')
    files = manifest['files']

    def read(path):
        ref = files[path]
        if not re.fullmatch('[a-f0-9]{64}', ref['sha256']):
            raise ValueError('invalid reference')
        raw = (directory / 'objects' / ref['sha256']).read_bytes()
        if len(raw) != ref['bytes'] or sha256(raw).hexdigest() != ref['sha256']:
            raise ValueError('object digest mismatch')
        return normalize_score_payload(json.loads(raw), aliases)

    yield from reconstruct(files, read, directory.name, end)


def accounts(root, cohort):
    for folder in sorted((Path(root) / 'userdata/.taiko-publications').iterdir()):
        if (folder.name.isdecimal() and not folder.is_symlink() and cohort_member(folder.name) == cohort
                and (folder / 'committed.json').is_file()):
            yield folder
