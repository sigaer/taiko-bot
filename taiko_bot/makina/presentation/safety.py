"""Fail closed at the final QQ text boundary, including metadata and button labels."""
import re

FORBIDDEN = re.compile(
    r'~[a-f0-9]{16}|#[a-f0-9]{12}|song:|:course:|songcourse|Chart\s*ID|chartId|rawChart|publicationId|actionId|fingerprint|'
    r'lifecycle|merge[_ ]topology|Evidence\s*Grade|Unknown|raw_cap|CompensationTier|MissionCompleted|'
    r'Publication|baseline|\bEXP\b|\bPB\b|\bFLAG\b|\bSpecialist\b|\bT[1-5]\b|'
    r'初始上限|同谱差额|原始成长值|沿用原推荐目标|原推荐动作|冻结.*Action|'
    r'achievement_id|item_id|purchase_id|source_reference|schema.version|evidence_event|inventory_entitlement|growth_memory|occurred_at|legacy_verified|'
    r'Traceback|sqlite3|数据库异常|raw reason|chart_id|publication_id|action_id|'
    r'legacy_profile|legacy_milestone|lower_bound|unavailable|coverage|catalog_revision|sequence|source_account', re.IGNORECASE)


class UnsafeCopy(ValueError):
    pass


def safe_name(value):
    if not isinstance(value, str):
        return ''
    value = re.sub(r'[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]', ' ', value)
    # Names can appear in OneBot text and in QQ markdown. Drop entire
    # mention/control sequences, including the private id, before truncation.
    value = re.sub(r'\[CQ:[^\]]*(?:\]|$)|<@[^>]*(?:>|$)', ' ', value, flags=re.I)
    value = re.sub(r'<qqbot-at-[^>]*(?:>|$)|@(?:everyone|全体成员)|!?\[[^]\n]*\]\([^)]*(?:\)|$)'
                   r'|(?:https?://|www\.)\S+', ' ', value, flags=re.I)
    value = ' '.join(value.split())
    if len(value) > 120:
        value = value[:119].rstrip() + '…'
    value = value.replace('[CQ:', '［CQ：').replace('<@', '＜＠')
    return '' if FORBIDDEN.search(value) else value


def check_visible(text, controls=()):
    values = (text, *(label for label, _ in controls))
    if any(not isinstance(value, str) or FORBIDDEN.search(value) for value in values):
        raise UnsafeCopy('unsafe Makina display text')
