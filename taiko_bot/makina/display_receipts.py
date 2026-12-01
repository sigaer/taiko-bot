"""Private, immutable Makina copies of actions the recommendation owner actually displayed."""
import json
import os
from pathlib import Path
import stat
import tempfile

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.portfolio.makina_display import valid_card

_MAX_CARD_BYTES = 16 * 1024
_SCOPE = ('batchId', 'publicationId', 'sequence', 'fingerprint', 'catalogRevision')


def _directory(root, player, batch, *, create=False):
    root = Path(root)
    try:
        valid_root = root.is_absolute() and root == root.resolve()
    except RuntimeError as error:
        raise ValueError('invalid Makina receipt root') from error
    if not valid_root:
        raise ValueError('invalid Makina receipt root')
    parent = root / 'recommendation-displays'
    folder = parent / digest([player, batch])
    for path in (root, parent, folder):
        if create:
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
    folder = _directory(root, player, scope['batchId'], create=True)
    account = digest(player)
    for projected in cards:
        _save(folder, account, scope, projected)


def read_display(root, player, scope, action_id):
    """Missing/invalid receipts are unavailable. Operational read failures abort settlement."""
    if not root:
        return None
    try:
        folder = _directory(root, player, scope['batchId'])
        path = folder / (digest(action_id) + '.json')
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise OSError('invalid recommendation receipt')
            data = stream.read(_MAX_CARD_BYTES + 1)
        if len(data) > _MAX_CARD_BYTES:
            return None
        saved = json.loads(data)
        action = saved['action']
        if (saved['account'] != digest(player) or saved['checksum'] != digest([saved['account'], action])
                or action['actionId'] != action_id
                or any(action[k] != scope[k] for k in _SCOPE)
                or not valid_card({k:v for k,v in action.items() if k not in _SCOPE})):
            return None
        return action
    except (FileNotFoundError, KeyError, ValueError, TypeError):
        return None
