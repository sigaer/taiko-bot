"""Stable diagnostic classifications. Original reasons stay in their owning ledger."""
from enum import Enum


class ReasonCode(str, Enum):
    NONE = 'NONE'
    SOURCE_INTERVAL_INVALID = 'SOURCE_INTERVAL_INVALID'
    PUBLICATION_CONFLICT = 'PUBLICATION_CONFLICT'
    TARGET_ALREADY_ACHIEVED = 'TARGET_ALREADY_ACHIEVED'
    TARGET_ALREADY_RECORDED = 'TARGET_ALREADY_RECORDED'
    CHART_UNAVAILABLE = 'CHART_UNAVAILABLE'
    COUNTER_UNKNOWN = 'COUNTER_UNKNOWN'
    SCORE_UNAVAILABLE = 'SCORE_UNAVAILABLE'
    ACCOUNT_CHANGED = 'ACCOUNT_CHANGED'
    UNBOUND = 'UNBOUND'
    SINGLE_ACCOUNT_REQUIRED = 'SINGLE_ACCOUNT_REQUIRED'
    AUTHORIZATION_CHANGED = 'AUTHORIZATION_CHANGED'
    RECOMMENDATION_UNAVAILABLE = 'RECOMMENDATION_UNAVAILABLE'
    GOAL_PENDING = 'GOAL_PENDING'
    VERIFIED = 'VERIFIED'
    ACCEPTED = 'ACCEPTED'
    ABANDONED = 'ABANDONED'
    PLAN_UPDATED = 'PLAN_UPDATED'
    TEMPORARILY_UNAVAILABLE = 'TEMPORARILY_UNAVAILABLE'


REASONS = {
    '谱面来源标识已变化': ReasonCode.ACCOUNT_CHANGED,
    '谱面记录或来源不足': ReasonCode.COUNTER_UNKNOWN,
    '未能确认首次游玩的起点': ReasonCode.COUNTER_UNKNOWN,
    '尚无可核验的游玩记录': ReasonCode.COUNTER_UNKNOWN,
    '成绩起点不足': ReasonCode.COUNTER_UNKNOWN,
    '接受前目标已达成': ReasonCode.TARGET_ALREADY_ACHIEVED,
    '接受前已有游玩记录': ReasonCode.TARGET_ALREADY_ACHIEVED,
    '目标状态不明': ReasonCode.COUNTER_UNKNOWN,
    '接受基线无效': ReasonCode.SOURCE_INTERVAL_INVALID,
    '来源不一致或目标记录不完整': ReasonCode.COUNTER_UNKNOWN,
    'Publication 区间不连续': ReasonCode.SOURCE_INTERVAL_INVALID,
    '同步时段无法核验': ReasonCode.SOURCE_INTERVAL_INVALID,
    '缺少有效的累计演奏次数增量': ReasonCode.COUNTER_UNKNOWN,
    '皇冠计数与演奏次数冲突': ReasonCode.COUNTER_UNKNOWN,
    '广场需要接受后同周的两次连续完整谱面快照': ReasonCode.SOURCE_INTERVAL_INVALID,
    '国行游玩时间超出可核验时段': ReasonCode.SOURCE_INTERVAL_INVALID,
    '多次游玩的成绩变更可能早于接受': ReasonCode.SOURCE_INTERVAL_INVALID,
    '首次游玩时间无法单独核验': ReasonCode.SOURCE_INTERVAL_INVALID,
    '缺少连续的原生 Publication 历史，仅重新建立观察起点': ReasonCode.SOURCE_INTERVAL_INVALID,
    '谱面已下架': ReasonCode.CHART_UNAVAILABLE,
    '曲目已下架': ReasonCode.CHART_UNAVAILABLE,
    '证据来源已变更': ReasonCode.ACCOUNT_CHANGED,
    '原推荐动作已撤销': ReasonCode.CHART_UNAVAILABLE,
    '原推荐批次或动作授权记录缺失': ReasonCode.RECOMMENDATION_UNAVAILABLE,
    '该皇冠里程碑已在其他周期确认': ReasonCode.TARGET_ALREADY_RECORDED,
    '已验证目标': ReasonCode.VERIFIED,
    '目标尚未迁移': ReasonCode.GOAL_PENDING,
    '已建立独立基线，等待新的成绩版本': ReasonCode.ACCEPTED,
    '玩家放弃': ReasonCode.ABANDONED,
    '未接受目标已按当前推荐重新编排': ReasonCode.PLAN_UPDATED,
}


def reason_code(raw):
    if isinstance(raw, ReasonCode):
        return raw
    if not raw:
        return ReasonCode.NONE
    if not isinstance(raw, str):
        return ReasonCode.TEMPORARILY_UNAVAILABLE
    prefix = '无法核实游玩时目标仍有效：'
    if raw.startswith(prefix):
        raw = raw[len(prefix):]
    return REASONS.get(raw, ReasonCode.TEMPORARILY_UNAVAILABLE)


class NoticeCode(str, Enum):
    NONE = 'NONE'
    INITIALIZED = 'INITIALIZED'
    PRACTICE_NOT_FOUND = 'PRACTICE_NOT_FOUND'
    ALREADY_HANDLED = 'ALREADY_HANDLED'
    ALREADY_ABANDONED = 'ALREADY_ABANDONED'
    ACCEPTED = 'ACCEPTED'
    ABANDONED = 'ABANDONED'
    CANNOT_ACCEPT = 'CANNOT_ACCEPT'
    SETTLED = 'SETTLED'
    EXCHANGED = 'EXCHANGED'
    EXCHANGE_LIMIT = 'EXCHANGE_LIMIT'
    EXCHANGE_EMPTY = 'EXCHANGE_EMPTY'
    EXCHANGE_ACCEPTED = 'EXCHANGE_ACCEPTED'
