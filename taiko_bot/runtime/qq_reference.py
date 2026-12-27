"""QQ 1.7.3 drops MessageExtInfo during model validation. Observe just one outgoing keyboard."""
from contextvars import ContextVar
from contextlib import contextmanager
from hashlib import sha256
import json

from nonebot.adapters.qq.event import C2CMessageCreateEvent, GroupMessageCreateEvent

_capture = ContextVar('makina_qq_receipt', default=None)


def _index(value):
    # This is opaque. In particular trailing '=' characters are significant.
    if not isinstance(value, str) or not value or len(value) > 4096 or not value.isprintable() or value != value.strip():
        return ''
    return sha256(value.encode()).hexdigest()


def inbound(event):
    """None means unquoted. Empty means malformed, never eligible for typed-command fallback."""
    if not isinstance(event, (GroupMessageCreateEvent, C2CMessageCreateEvent)):
        return None
    scene = event.message_scene
    fields = [item.partition('=') for item in (scene.ext if scene else ())]
    refs = [v for k, sep, v in fields if k.strip().casefold() == 'ref_msg_idx']
    if not refs and event.message_type != 103 and not event.msg_elements:
        return None
    if len(refs) != 1 or event.message_type not in (103, None) or not scene:
        return ''
    if (refs[0] in (event.id, event.msg_idx)
            or any(k != 'ref_msg_idx' for k, _, _ in fields if k.strip().casefold() == 'ref_msg_idx')
            or any(k == 'msg_idx' and v == refs[0] for k, _, v in fields)):
        return ''
    for part in event.msg_elements or ():
        if part.msg_idx and part.msg_idx != refs[0]:
            return ''
        if part.author and 'bot' in part.author.model_fields_set and not part.author.bot:
            return ''
    return _index(refs[0])


class Receipt:
    def __init__(self, event, keyboard):
        self.key = ''
        self.count = 0
        self.endpoint = (f'/v2/groups/{event.group_openid}/messages' if isinstance(event, GroupMessageCreateEvent)
                         else f'/v2/users/{event.get_user_id()}/messages')
        self.message = event.id
        self.keys = keyboard.model_dump(mode='json', exclude_none=True)

    def observe(self, request, response):
        if not (request.method == 'POST' and request.url.path.endswith(self.endpoint)
                and isinstance(request.json, dict) and request.json.get('keyboard') == self.keys
                and request.json.get('msg_id') in (None, self.message) and response.status_code == 200):
            return
        self.count += 1
        self.key = ''
        if self.count == 1:
            self.key = _index(json.loads(response.content).get('ext_info', {}).get('ref_idx'))


def observe(request, response):
    slot = _capture.get()
    if slot is not None:
        try:
            slot.observe(request, response)
        except (TypeError, AttributeError, ValueError, UnicodeError):
            # A malformed extension cannot change delivery success or cause a retry.
            slot.key = ''


@contextmanager
def capture(event, keyboard):
    slot = Receipt(event, keyboard) if keyboard and isinstance(event, (GroupMessageCreateEvent, C2CMessageCreateEvent)) else None
    token = _capture.set(slot)
    try:
        yield slot
    finally:
        _capture.reset(token)
