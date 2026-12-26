"""Keep an old chat button from pointing at a different account or conversation.

The suffix only detects a stale context. It conveys no authority. A command
typed without it still goes through the regular identity and ownership checks.
"""
from hmac import compare_digest
import re

from taiko_bot.portfolio.acceptance import digest


_TAG = re.compile(r' ~([a-f0-9]{16}(?:-[a-f0-9]{12})?)$')
EDIT_LIST = frozenset(('r2.list_clear', 'r2.list_keep', 'r2.list_remove', 'r2.list_top'))


class StaleButton(Exception):
    """No operation or player-specific reply is allowed in this context."""


def split(text):
    match = _TAG.search(text)
    return (text[:match.start()], match[1]) if match else (text, '')


def _tag(grant, conversation, action):
    return digest([grant.player_id, grant.source, grant.binding_observation, conversation,
                   action.page_name, action.verb, action.number, action.page, action.preference])[:16]


def matches(grant, action):
    if not action.button_ref:
        return True
    context, _, content = action.button_ref.partition('-')
    return bool(action.conversation and (action.verb in EDIT_LIST) == bool(content)
                and compare_digest(context, _tag(grant, action.conversation, action)))


def list_stamp(rows):
    # Include the selection behind each number. Positions can eventually
    # be reused, and a confirmation cannot clear additions it never showed.
    return digest([(r['position'], r['chart'], r['role'], r['target_id'], r['origin'], r['cursor'],
                    r['added_at']) for r in rows])


def check_list(command, rows):
    if command.button_ref:
        context, _, content = command.button_ref.partition('-')
        if not compare_digest(content, digest([context, list_stamp(rows)])[:12]):
            raise StaleButton()


def bind(grant, command, controls, feature):
    from .qq import parse

    def scoped(text):
        # Anonymous cards deliberately end with a public entry point.
        # Confirmation and cancellation already address a specific preview.
        if command.verb == 'r2.confirm' and text == 'makina':
            return text
        action = parse(text)
        if not action or action.share_ref or action.page_name in ('用法', '帮助'):
            return text
        tag = _tag(grant, command.conversation, action)
        if action.verb in EDIT_LIST:
            tag += '-' + digest([tag, feature['list_stamp']])[:12]
        return text + ' ~' + tag

    return tuple((label, scoped(text)) for label, text in controls)
