"""Private, immutable Makina copies of actions the recommendation owner actually displayed."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
import tempfile

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.makina_display import valid_card

_MAX_CARD_BYTES = 16 * 1024
_SCOPE = ('batchId', 'publicationId', 'sequence', 'fingerprint', 'catalogRevision')


def _root(root):
    root = Path(root)
    try:
        valid_root = root.is_absolute() and root == root.resolve()
    except RuntimeError as error:
        raise ValueError('invalid Makina receipt root') from error
    if not valid_root:
        raise ValueError('invalid Makina receipt root')
    return root


def _directory(root, player, batch):
    root = _root(root)
    parent = root / 'recommendation-displays'
    folder = parent / digest([player, batch])
    for path in (root, parent, folder):
        path.mkdir(mode=0o700, exist_ok=True, parents=path == root)
        if not stat.S_ISDIR(path.lstat().st_mode):
            raise ValueError('invalid recommendation receipt directory')
    return folder


def _save(folder, account, scope, projected):
    action = dict(projected, **scope)
    payload = json.dumps(dict(account=account, action=action, checksum=digest([account, action])), ensure_ascii=False,
                         allow_nan=False, separators=(',', ':')).encode()
    if len(payload) > _MAX_CARD_BYTES:
        return
    path = folder / (digest(projected['actionId']) + '.json')
    try:
        path.lstat()  # An immutable receipt never needs to be overwritten.
        return
    except FileNotFoundError:
        pass
    fd, temporary = tempfile.mkstemp(prefix='.receipt-', dir=folder)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            pass
    finally:
        os.unlink(temporary)


def save_displays(root, player, scope, cards):
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        from da2.growth import save_cards
        receipts = []
        account = digest(player)
        for projected in cards:
            action = dict(projected, **scope)
            checksum = digest([account, action])
            body = dict(account=account, action=action, checksum=checksum)
            if len(json.dumps(body, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()) <= _MAX_CARD_BYTES:
                receipts.append((action['actionId'], json.dumps(action), checksum))
        save_cards(player, scope['batchId'], receipts)
        return
    folder = _directory(root, player, scope['batchId'])
    account = digest(player)
    for projected in cards:
        _save(folder, account, scope, projected)


@contextmanager
def _open_dir(path, parent=None):
    """Pin each validated directory while opening its children. Never follow a replacement link."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except (FileNotFoundError, NotADirectoryError):
        yield None
        return
    try:
        yield fd
    finally:
        os.close(fd)


def read_displays(root, player, requests):
    """One lookup set. Every receipt still passes its original account, checksum, scope and card checks."""
    requests = tuple(requests)
    result = [None] * len(requests)
    if not root or not requests:
        return result
    account = digest(player)
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        from da2.growth import read_cards
        rows = read_cards(player, {(scope['batchId'], key) for scope, key in requests})
        if not isinstance(rows, dict):
            raise ValueError('invalid recommendation receipt lookup')
        return [_read(account, scope, key, rows=rows) for scope, key in requests]
    try:
        root = _root(root)
    except ValueError:
        return result
    # Resolve and pin the root only once per call. Reading large old lists one
    # batch at a time bounds open files even when the requested order is mixed.
    groups = {}
    for index, (scope, key) in enumerate(requests):
        try:
            groups.setdefault(scope['batchId'], []).append((index, scope, key))
        except (KeyError, TypeError):
            continue
    with _open_dir(root) as base:
        if base is None:
            return result
        with _open_dir('recommendation-displays', base) as parent:
            if parent is None:
                return result
            for batch, cards in groups.items():
                with _open_dir(digest([player, batch]), parent) as folder:
                    if folder is not None:
                        for index, scope, key in cards:
                            result[index] = _read(account, scope, key, folder=folder)
    return result


def read_display(root, player, scope, action_id):
    return read_displays(root, player, ((scope, action_id),))[0]


def _read(account, scope, action_id, *, rows=None, folder=None):
    """Missing/invalid receipts are unavailable. Operational read failures abort settlement."""
    try:
        if rows is not None:
            receipt = rows.get((scope['batchId'], action_id))
            if not receipt:
                return None
            saved = dict(account=account, action=receipt[0], checksum=receipt[1])
        else:
            path = digest(action_id) + '.json'
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=folder)
            with os.fdopen(fd, 'rb') as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise OSError('invalid recommendation receipt')
                data = stream.read(_MAX_CARD_BYTES + 1)
            if len(data) > _MAX_CARD_BYTES:
                return None
            saved = json.loads(data)
        action = saved['action']
        if (saved['account'] != account or saved['checksum'] != digest([account, action])
                or action['actionId'] != action_id
                or any(type(action[k]) is not type(scope[k]) or action[k] != scope[k] for k in _SCOPE)
                or not valid_card({k:v for k,v in action.items() if k not in _SCOPE})):
            return None
        return action
    except (FileNotFoundError, KeyError, ValueError, TypeError):
        return None
