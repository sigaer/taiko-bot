"""Content-free counters, one line per production request. Never record names, text or indices."""
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import blake2s
import os
from time import monotonic

_active = ContextVar('makina_button_facts', default=None)
_salt = os.urandom(16)


_CALLS = {'主页': 'home', '聊聊': 'chat', '周计划': 'week', '挑首歌': 'pick', '清单': 'list',
          '商店': 'shop', '衣橱': 'closet', '羁绊故事': 'bond', '回忆相册': 'album', '新回信': 'letter',
          '更新并结算': 'combined', '更多': 'more', '结算': 'settle', '试穿': 'try', '试戴': 'try'}


def invocation(command):
    # Record only allowlisted route classes. A direct command may also be typed.
    page = command.page_name
    if page in ('更多', '回信') and command.preference:
        page = command.preference
    if command.verb == 'select':
        if command.selection in ('换一批', '确认换批'):
            mark(call='rotate' if command.selection == '换一批' else 'rotate_confirm')
        else:
            mark(call='legacy_try' if command.selection.startswith(('试穿', '试戴')) else 'selection')
    elif page in _CALLS:
        mark(call=_CALLS[page])


def correlate(field, index):
    # Only link the same card within this process and fifteen-minute window.
    # The salt never leaves memory. This tag is never a lookup or authority key.
    if _active.get() is not None and index:
        window = int(monotonic() // 900)
        mark(**{field: blake2s(f'{window}/{index}'.encode(), key=_salt, digest_size=6).hexdigest()})


def mark(**values):
    current = _active.get()
    if current is not None:
        current.update(values)


@contextmanager
def measure(channel, reference):
    if os.getenv('TAIKO_MESSAGE_MODE') != 'live':
        yield
        return
    fields = dict(channel=channel, received=int(bool(reference)), malformed=int(reference == ''))
    token = _active.set(fields)
    correlate('from_card', reference)
    started = monotonic()
    try:
        yield
    finally:
        _active.reset(token)
        fields['ms'] = int(1000 * (monotonic() - started))
        print('makina-buttons', *(f'{k}={v}' for k, v in fields.items()), flush=True)
