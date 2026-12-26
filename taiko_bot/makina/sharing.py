"""One share flow for every keepsake: preview, confirm in the same chat, or cancel. Nothing is ever pushed.

A provider implements share_card(conn, grant, kind, number, now) and returns a
KeepsakeCard, or None when there is nothing to share. A provider with its own
picture returns its own frozen DTO and also defines
  share_draw(canvas, y, card) -> bottom    share_panels(card) -> tuple[Panel, ...]
"""
from dataclasses import asdict
from importlib import import_module
import json
import re

from taiko_bot.portfolio.acceptance import digest
from . import memories
from .ledger import encode
from .presentation.keepsakes import KeepsakeCard, ShareScreen
from .qq import Command

TTL = 600
PROVIDERS = {'回忆': 'keepsakes', '季度': 'chapters', '周年': 'chapters', '回信': 'correspondence'}
NUMBERED = ('回忆', '季度', '回信')
BACK = {'回忆': '个人回忆', '季度': '季度', '周年': '周年', '回信': '回信'}
ShareCard = KeepsakeCard


def parse(tail):
    match = re.fullmatch(r'分享\s+(?:(' + '|'.join(NUMBERED) + r')\s+#?([1-9][0-9]{0,8})|(周年))', tail)
    if match:
        return Command('分享', 'r2.share', int(match[2]) if match[2] else None, preference=match[1] or match[3])
    verb = {'确认分享': 'r2.confirm', '取消分享': 'r2.cancel'}.get(tail)
    return Command(tail, verb) if verb else None


def _provider(kind):
    return import_module('.' + PROVIDERS[kind], __package__)


def _content(conn, grant, kind, number, now):
    read = getattr(_provider(kind), 'share_card', None)
    return read(conn, grant, kind, number, now) if read else None


def _stamp(grant, kind, number, card):
    """Covers the account, its binding and every visible word."""
    return digest([grant.player_id, grant.source, grant.binding_observation, kind, number, asdict(card)])


def _pending(conn, player):
    row = conn.execute("SELECT value FROM makina_setting WHERE player=? AND name='share'", (player,)).fetchone()
    return json.loads(row[0]) if row else None


def _drop(conn, player):
    return conn.execute("DELETE FROM makina_setting WHERE player=? AND name='share'", (player,)).rowcount


def _scope(grant, command):
    return digest([grant.binding_observation, command.conversation])


def _ready(conn, grant, command, now):
    """(outcome, pending, card): still authorized, still in time and word for word what was previewed."""
    pending = _pending(conn, grant.player_id)
    if not pending or pending.get('scope') != _scope(grant, command):
        return 'share_none', None, None
    if command.verb == 'r2.share' and pending['preview'] != command.attempt:
        return 'share_none', None, None
    if not pending['at'] <= now <= pending['at'] + TTL:
        return 'share_expired', pending, None
    if command.verb == 'r2.confirm' and not conn.execute(
            "SELECT 1 FROM makina_visit WHERE player=? AND page='分享' AND subject=? "
            "AND delivered_at BETWEEN ? AND ? LIMIT 1",
            (grant.player_id, 'preview/' + pending['preview'], pending['at'], now)).fetchone():
        return 'share_none', None, None
    card = _content(conn, grant, pending['kind'], pending['number'], now)
    if card is None or _stamp(grant, pending['kind'], pending['number'], card) != pending['stamp']:
        return 'share_changed', pending, None
    return 'share_ready', pending, card


def verify_share(ledger, grant, command, card, now):
    """Check the ten-minute window and cancellation again at the transport fence."""
    with ledger.snapshot() as conn:
        outcome, _, current = _ready(conn, grant, command, now)
        if outcome != 'share_ready' or current != card:
            raise ValueError('分享预览已变更，请重新预览')


def act(conn, grant, command, now):
    player = grant.player_id
    grant.verify()
    if command.verb == 'r2.cancel':
        pending = _pending(conn, player)
        if not pending or pending.get('scope') != _scope(grant, command):
            return 'share_none'
    if command.verb != 'r2.confirm':
        memories.shared(conn, player)  # the pending row that locates an earlier share is about to go
    if command.verb == 'r2.cancel':
        return 'share_cancelled' if _drop(conn, player) else 'share_none'
    if command.verb == 'r2.confirm':
        # The preview stays valid until it expires, so a failed send can be asked for again.
        return _ready(conn, grant, command, now)[0]
    card = _content(conn, grant, command.preference, command.number, now)
    if card is None:
        if (_pending(conn, player) or {}).get('scope') == _scope(grant, command):
            _drop(conn, player)
        return 'share_missing'
    value = dict(kind=command.preference, number=command.number, at=now,
                 scope=_scope(grant, command), preview=command.attempt,
                 stamp=_stamp(grant, command.preference, command.number, card))
    conn.execute("INSERT INTO makina_setting(player,name,value,updated_at) VALUES(?,'share',?,?) ON CONFLICT(player,name) "
                 'DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at', (player, encode(value), now))
    return 'share_ready'


def attach(conn, grant, command, outcome, now):
    """The page reads the card again. A change between the two reads is refused, never shown."""
    pending = card = None
    if outcome == 'share_ready':
        outcome, pending, card = _ready(conn, grant, command, now)
    kind = pending['kind'] if pending else command.preference or '回忆'
    provider = _provider(kind)
    custom = card is not None and not isinstance(card, KeepsakeCard)
    return ShareScreen(command.page_name == '确认分享', outcome, card, f'makina {BACK[kind]}',
                       provider.share_draw if custom else None, provider.share_panels(card) if custom else ())
