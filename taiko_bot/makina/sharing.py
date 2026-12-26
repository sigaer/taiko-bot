"""One share flow for every keepsake: preview, confirm in the same chat, or cancel. Nothing is ever pushed.

A provider implements share_card(conn, grant, kind, number, now) and returns a
KeepsakeCard, or None when there is nothing to share. A provider with its own
picture returns its own frozen DTO and also defines
  share_draw(canvas, y, card) -> bottom    share_panels(card) -> tuple[Panel, ...]
"""
from dataclasses import asdict, dataclass, replace
from importlib import import_module
import json
import re

from taiko_bot.portfolio.acceptance import digest
from . import delivery_retry
from .ledger import encode
from .presentation.keepsakes import KeepsakeCard, ShareScreen
from .qq import Command

TTL = 600
PROVIDERS = {'回忆': 'keepsakes', '季度': 'chapters', '周年': 'chapters', '回信': 'correspondence'}
NUMBERED = ('回忆', '季度', '回信')
BACK = {'回忆': '个人回忆', '季度': '季度', '周年': '周年', '回信': '回信'}
ShareCard = KeepsakeCard


@dataclass(frozen=True, slots=True)
class Confirmation:
    """Transaction result carried only to the page read and the delivery fence."""
    preview: str


class PreviewChanged(ValueError):
    """A pending preview no longer authorizes the card prepared for delivery."""

    def __init__(self, outcome):
        super().__init__('分享预览已变更，请重新预览')
        self.outcome = 'share_expired' if outcome == 'share_expired' else 'share_changed'


def _reference(preview):
    return digest(['share', preview])[:12]


def controls(command, buttons):
    """Bind interactive buttons to this preview even after newer previews in the same chat."""
    if command.conversation and command.verb == 'r2.share':
        ref = _reference(command.attempt)
        return tuple((label, text + ' #' + ref if text in ('makina 确认分享', 'makina 取消分享') else text)
                     for label, text in buttons)
    return buttons


def parse(tail):
    match = re.fullmatch(r'分享\s+(?:(' + '|'.join(NUMBERED) + r')\s+#?([1-9][0-9]{0,8})|(周年))', tail)
    if match:
        return Command('分享', 'r2.share', int(match[2]) if match[2] else None, preference=match[1] or match[3])
    match = re.fullmatch(r'(确认分享|取消分享)(?: #([a-f0-9]{12}))?', tail)
    if match:
        verb = {'确认分享': 'r2.confirm', '取消分享': 'r2.cancel'}[match[1]]
        return Command(match[1], verb, share_ref=match[2] or '')


def _provider(kind):
    return import_module('.' + PROVIDERS[kind], __package__)


def _content(conn, grant, kind, number, now, *, writing=False):
    provider = _provider(kind)
    # A stored letter may need a dated amendment. Only an authorized
    # action owns the write transaction. The transport fence never does.
    prepare = getattr(provider, 'prepare_share', None) if writing else None
    read = prepare or getattr(provider, 'share_card', None)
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


def _matches(pending, grant, command):
    return (pending and pending.get('scope') == _scope(grant, command)
            and (command.share_ref == '' or _reference(pending['preview']) == command.share_ref))


def _acknowledged(conn, grant, pending, now):
    return conn.execute(
        "SELECT 1 FROM makina_visit WHERE player=? AND kind IN ('visit','unidentified') AND page='分享' AND subject=? "
        "AND delivered_at BETWEEN ? AND ? LIMIT 1",
        (grant.player_id, 'preview/' + pending['preview'], pending['at'], now)).fetchone()


def select_preview(conn, grant, command, now):
    """Resolve a typed action once, before competing for the growth writer.

    Two previews can have identical content and second-resolution timestamps.
    Never fall through to a preview or its first ACK arriving during the wait.
    The writer and transport still check the live, delivered preview.
    """
    pending = _pending(conn, grant.player_id) if conn is not None else None
    if not _matches(pending, grant, command):
        return replace(command, share_ref=None)
    if (command.verb == 'r2.confirm' and not _acknowledged(conn, grant, pending, now)
            and not delivery_retry.has_preview(conn, grant, pending['preview'], pending['at'], now)):
        return replace(command, share_ref=None)
    return replace(command, share_ref=_reference(pending['preview']))


def _ready(conn, grant, command, now, *, writing=False):
    """(outcome, pending, card): still authorized, still in time and word for word what was previewed."""
    pending = _pending(conn, grant.player_id)
    if not _matches(pending, grant, command):
        return 'share_none', None, None
    if command.verb == 'r2.share' and pending['preview'] != command.attempt:
        return 'share_none', None, None
    if not pending['at'] <= now <= pending['at'] + TTL:
        return 'share_expired', pending, None
    if command.verb == 'r2.confirm' and not _acknowledged(conn, grant, pending, now):
        return 'share_none', None, None
    card = _content(conn, grant, pending['kind'], pending['number'], now, writing=writing)
    if card is None or _stamp(grant, pending['kind'], pending['number'], card) != pending['stamp']:
        return 'share_changed', pending, None
    return 'share_ready', pending, card


def verify_share(ledger, grant, command, preview, card, now):
    """Check the ten-minute window and cancellation again at the transport fence."""
    with ledger.snapshot() as conn:
        outcome, pending, current = _ready(conn, grant, command, now)
        if outcome != 'share_ready' or pending['preview'] != preview or current != card:
            raise PreviewChanged(outcome)


def act(conn, grant, command, now):
    player = grant.player_id
    grant.verify()
    if command.verb == 'r2.cancel':
        pending = _pending(conn, player)
        if not _matches(pending, grant, command):
            return 'share_none'
        return 'share_cancelled' if _drop(conn, player) else 'share_none'
    if command.verb == 'r2.confirm':
        # The preview stays valid until it expires, so a failed send can be asked for again.
        outcome, pending, _ = _ready(conn, grant, command, now, writing=True)
        return Confirmation(pending['preview']) if outcome == 'share_ready' else outcome
    card = _content(conn, grant, command.preference, command.number, now, writing=True)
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
    if isinstance(outcome, Confirmation) or outcome == 'share_ready':
        confirmation = outcome if isinstance(outcome, Confirmation) else None
        outcome, pending, card = _ready(conn, grant, command, now)
        if confirmation and pending and pending['preview'] != confirmation.preview:
            outcome, pending, card = 'share_changed', None, None
    kind = pending['kind'] if pending else command.preference or '回忆'
    provider = _provider(kind)
    custom = card is not None and not isinstance(card, KeepsakeCard)
    return ShareScreen(command.page_name == '确认分享', outcome, card, f'makina {BACK[kind]}',
                       provider.share_draw if custom else None, provider.share_panels(card) if custom else ())
