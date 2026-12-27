"""Reconstruct a synthetic 0.52.0 keyboard for inbound compatibility tests only."""
from types import SimpleNamespace

from taiko_bot.makina import button_scope, checklist, sharing, visits
from taiko_bot.makina.qq import parse
from taiko_bot.portfolio.acceptance import digest


def old_actions(w, reply, *, actor=None, event=None, conversation=None):
    actor = actor or w.fx.actor
    event = event or SimpleNamespace(group_openid='A')
    room = conversation or visits.conversation_key(event, actor)
    with w.fx.reader.grant(actor) as grant, w.engine.ledger.snapshot() as tx:
        def old(text):
            cmd = parse(text)
            if not cmd:
                return text
            if cmd.verb in ('r2.confirm', 'r2.cancel'):
                pending = sharing._pending(tx, grant.player_id)
                return text + ' #' + digest(['share', pending['preview']])[:12]
            tag = button_scope._tag(grant, room, cmd)
            if cmd.verb in button_scope.EDIT_LIST:
                rows = checklist.entries(tx, grant.player_id)
                tag += '-' + digest([tag, button_scope.list_stamp(rows)])[:12]
            return text + ' ~' + tag

        return {label: old(text) for label, text in reply.controls}
