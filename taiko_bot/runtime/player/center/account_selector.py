"""Per-request binding slot selection for player query commands.

The first argument of an account query may be ``uN`` (``u0`` for the
read-only merged account).  The parser stores that choice on the event so the
center provider can select the same binding and observation throughout one
request.  Nothing here changes the persisted current slot.
"""
from __future__ import annotations

from dataclasses import replace
import re


_ACCOUNT_ARGUMENT = re.compile(r"^\s*[uU](0|[1-9]\d*)(?:\s+|$)")
_SLOT_ATTRIBUTE = "_taiko_account_slot"
_TARGET_ATTRIBUTE = "_taiko_account_target"
_TEXT_ATTRIBUTE = "_taiko_account_cleaned_text"


def take_account_argument(arguments: str) -> tuple[int | None, str]:
    """Remove one leading ``uN`` argument and return it with the remainder."""
    text = str(arguments or "")
    match = _ACCOUNT_ARGUMENT.match(text)
    if match is None:
        return None, text
    return int(match.group(1)), text[match.end():]


def set_slot(event, slot: int) -> None:
    object.__setattr__(event, _SLOT_ATTRIBUTE, int(slot))


def get_slot(event) -> int | None:
    return getattr(event, _SLOT_ATTRIBUTE, None)


def set_target(event, principal: str) -> None:
    object.__setattr__(event, _TARGET_ATTRIBUTE, str(principal or ""))


def get_target(event) -> str:
    return str(getattr(event, _TARGET_ATTRIBUTE, "") or "")


def set_cleaned_text(event, text: str) -> None:
    object.__setattr__(event, _TEXT_ATTRIBUTE, str(text).strip())


def cleaned_text(event) -> str | None:
    return getattr(event, _TEXT_ATTRIBUTE, None)


def _current_event():
    try:
        from nonebot.matcher import current_event
        return current_event.get(None)
    except Exception:
        return None


def selected_rows(principal: str, rows, virtual: bool):
    """Return request-specific rows, merged flag and a user-facing error."""
    event = _current_event()
    slot = get_slot(event) if event is not None else None
    if slot is None or event is None or get_target(event) != str(principal or ""):
        return rows, virtual, None
    if not rows:
        return rows, virtual, None
    if slot == 0:
        if len(rows) < 2:
            return rows, virtual, "当前只有一个绑定账号，无法使用 u0 合并账户。"
        return rows, True, None
    if slot > len(rows):
        available = (f"u0（合并）或 u1~u{len(rows)}" if len(rows) >= 2
                     else (f"u1~u{len(rows)}" if len(rows) > 1 else "u1"))
        return rows, virtual, f"当前仅可使用 {available}，没有 u{slot}。"
    index = slot - 1
    selected = [replace(row, current=(1 if position == index else 0))
                for position, row in enumerate(rows)]
    return selected, False, None
