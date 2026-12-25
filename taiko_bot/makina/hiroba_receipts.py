"""Private source observation receipts, scoped to an exact native commit and score object."""
import json
import os
from pathlib import Path
import re
import tempfile
import stat

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.outcomes import CUMULATIVE, row_chart_id, source_time

_MAX_BYTES = 4 * 1024 * 1024


def _scope(root, player, manifest):
    if (not root or manifest.get('identity') != player or type(manifest.get('sequence')) is not int
            or not re.fullmatch('[a-f0-9]{32}', str(manifest.get('commitId')))):
        return None
    root = Path(root)
    if 'TAIKO_DA2_RUN_ID' not in os.environ and (not root.is_absolute() or root != root.resolve()):
        return None
    content = manifest['files']['current']['sha256']
    if not re.fullmatch('[a-f0-9]{64}', content):
        return None
    account = digest(player)
    path = root / 'hiroba-observations' / account / (manifest['commitId'] + '.json')
    return path, dict(schema=1, account=account, sequence=manifest['sequence'], commit=manifest['commitId'],
                      source='hiroba', object=content)


def _private_path(path, root, *, create):
    root = Path(root)
    if path != path.resolve():
        return False
    protected = (root, path.parent.parent, path.parent)
    if any(directory.exists() and (not directory.is_dir() or directory.stat().st_mode & 0o077)
           for directory in protected):
        return False
    if create:
        # pathlib's parents=True applies the default mode to intermediate
        # directories. Create each missing directory with the private mode.
        missing = []
        for parent in path.parents:
            if parent.exists():
                break
            missing.append(parent)
        for parent in reversed(missing):
            parent.mkdir(mode=0o700, exist_ok=True)
    return all(directory.is_dir() for directory in protected)


def _row_hash(raw_chart, row):
    return digest([raw_chart, row.get('update_datetime'), row.get('_hiroba_crown'), row.get('_hiroba_badge'),
                   [row.get(k) for k in CUMULATIVE]])


def _proof(value):
    if not isinstance(value, dict):
        return None
    start, counters = value.get('started_at'), value.get('required_counters')
    if not isinstance(counters, list) or source_time(start) is None:
        return None
    return dict(started_at=start, required_counters=[k for k in CUMULATIVE if k in counters])


def write_proofs(root, player, manifest, rows, proofs):
    """Only the successful source acquisition calls this with its actually retained rows."""
    scope = _scope(root, player, manifest)
    if scope is None:
        return
    path, header = scope
    entries, seen = {}, set()
    for row in rows:
        key = row_chart_id(row)
        proof = _proof(proofs.get(key))
        if key in seen:
            entries.pop(key, None)
        elif key and proof:
            entries[key] = dict(row=_row_hash(key, row), proof=proof)
        seen.add(key)
    if not entries:
        return
    payload = json.dumps(dict(header=header, charts=entries), separators=(',', ':')).encode()
    if len(payload) > _MAX_BYTES:
        return
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        from da2.growth import write_proof
        write_proof(player, manifest['commitId'], payload)
        return
    if not _private_path(path, root, create=True):
        return
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix='.capture-')
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temp, path)
        except FileExistsError:
            pass  # Each immutable Publication has at most one producer receipt.
    finally:
        Path(temp).unlink(missing_ok=True)


def _renamed(player, saved, header):
    """PostgreSQL only: the same commit can be named by more than one verified digest."""
    if ('TAIKO_DA2_RUN_ID' not in os.environ or not isinstance(saved, dict)
            or dict(saved, object=header['object']) != header):
        return False
    from da2.growth import same_score_object
    return same_score_object(player, header['commit'], saved['object'], header['object'])


def read_proofs(root, player, manifest, current, raw_chart_ids):
    meta = current.get('_meta') or {}
    if (meta.get('source') != 'hiroba' or str(meta.get('source_account', '')) != player
            or meta.get('merge_topology')):
        return {}
    try:
        scope = _scope(root, player, manifest)
        if scope is None:
            return {}
        path, header = scope
        if 'TAIKO_DA2_RUN_ID' in os.environ:
            from da2.growth import read_proof
            saved = read_proof(player, manifest['commitId']) or {}
        else:
            if not _private_path(path, root, create=False):
                return {}
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(fd)
                if info.st_mode & 0o077 or not stat.S_ISREG(info.st_mode):
                    return {}
                data = stream.read(_MAX_BYTES + 1)
            if len(data) > _MAX_BYTES:
                return {}
            saved = json.loads(data)
        if saved['header'] != header and not _renamed(player, saved['header'], header):
            return {}
        if not isinstance(saved['charts'], dict):
            return {}
        result = {}
        for row in current['songs']:
            chart = row_chart_id(row)
            raw = raw_chart_ids.get(chart)
            entry = saved['charts'].get(raw)
            if raw and isinstance(entry, dict) and entry.get('row') == _row_hash(raw, row):
                proof = _proof(entry.get('proof'))
                if proof:
                    result[chart] = proof
        return result
    except (OSError, KeyError, ValueError, TypeError, RuntimeError):
        return {}
