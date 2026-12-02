"""Business command results, without transport or user copy."""
from dataclasses import dataclass
from .reason_codes import NoticeCode, ReasonCode


@dataclass(frozen=True, slots=True)
class Notice:
    code: NoticeCode = NoticeCode.NONE
    reason: ReasonCode = ReasonCode.NONE
    completed: int = 0
    replacement_number: int | None = None
