"""Text UX for opt-in recommendations, independent of platform buttons."""
from dataclasses import dataclass
import re

DIMENSIONS = {'大歌力': 'daigouryoku', '体力': 'stamina', '高速处理': 'speed',
              '精度力': 'accuracy_power', '节奏处理': 'rhythm', '复合处理': 'complex'}
TARGETS = {'极': 'goku', '紫雅': 'ziya', '粉雅': 'fenya', '金雅': 'jinya',
           'FC': 'full_combo', 'DF': 'dondaful'}
USAGE = ('试点用法：推荐歌曲 试点 M0/M1/M2/M3 综合；冲分 紫雅；皇冠 FC/DF；'
         '专项 体力；自由探索（最多20首，每页5首，可追加 第2页）。反馈：推荐歌曲 反馈 <会话> <序号> <选项>')


@dataclass(frozen=True)
class PilotRequest:
    model: str
    mode: str
    basis: str = 'rating'
    target_key: str | None = None
    page: int = 1


def parse_request(tail):
    parts = tail.split()
    page = 1
    if parts and re.fullmatch(r'第[1-4]页', parts[-1]):
        page = int(parts.pop()[1])
    if len(parts) < 3 or parts[0] != '试点' or parts[1] not in ('M0', 'M1', 'M2', 'M3'):
        raise ValueError(USAGE)
    model, mode = parts[1:3]
    if mode in ('综合', '自由探索') and len(parts) == 3:
        return PilotRequest(model, mode, page=page)
    if len(parts) == 4:
        value = parts[3]
        if mode == '专项' and value in DIMENSIONS:
            return PilotRequest(model, mode, DIMENSIONS[value], page=page)
        if mode == '冲分' and value in ('极', '紫雅', '粉雅', '金雅'):
            return PilotRequest(model, mode, target_key=TARGETS[value], page=page)
        if mode == '皇冠' and value.upper() in ('FC', 'DF'):
            return PilotRequest(model, mode, target_key=TARGETS[value.upper()], page=page)
    raise ValueError(USAGE)


def _safe_title(value):
    return re.sub(r'[\x00-\x1f\x7f]', ' ', str(value))[:100]


def render(rows, request, *, token=None):
    lines = [f'推荐试点 {request.model} · {request.mode}（候选对照）']
    start = (request.page - 1) * 5
    visible = rows[start:start + 5]
    lines.append(f'第{request.page}页 · 共{len(rows)}首；其他页请在原命令后追加 第2页 等（重新查询）。')
    if not rows:
        lines.append('现有算法未返回符合条件的候选。')
    if rows and not visible:
        lines.append('本页没有候选，请查看前面的页数。')
    for i, row in enumerate(visible, start + 1):
        pb = row.get('score')
        target = row.get('target_score')
        target_label = {'full_combo': '全连', 'dondaful': '全良'}.get(row.get('target_key'), '探索/专项练习')
        difficulty = {1: '简单', 2: '普通', 3: '困难', 4: '鬼', 5: '里'}.get(row['level'], str(row['level']))
        lines.append(f"{i}. {_safe_title(row['title'])} · {difficulty} · {request.mode}")
        lines.append(f"PB：{pb if pb is not None else '未游玩/暂无可靠记录'}；目标：{target if target is not None else target_label}"
                     + (f'；分差：{target - pb:+}' if target is not None and pb is not None else ''))
        if 'indicator_deviation_percent' in row:
            lines.append(f"理由：该谱面指标较个人 best20 谱面参考偏差 {row['indicator_deviation_percent']:+.1%}，"
                         + ('在严格匹配区间内。' if row.get('is_in_strict_range') else '作为扩展练习候选。'))
        else:
            lines.append('理由：当前尚未完成此目标，沿用既有目标推荐的匹配结果。')
        ref = row.get('cohort')
        if ref:
            lines.append(f"同 Rating 群体 PB 中间50%：{ref['scoreQ25']:g}–{ref['scoreQ75']:g}；中位数 {ref['scoreQ50']:g}；人数 {ref['distinctPlayerCount']} / ESS {ref['effectiveSampleSize']:g} / 覆盖 {ref['coverage']:.0%}。")
            if row.get('target_key') in ('full_combo', 'dondaful'):
                obs = ref['observed']
                lines.append(f"群体观察：Clear {obs['clear']} / FC {obs['fc']} / DF {obs['df']}，分母 {obs['denominator']}。")
            if target is not None:
                relation = '高于' if target > ref['scoreQ75'] else '低于' if target < ref['scoreQ25'] else '位于'
                lines.append(f'正式目标{relation}群体中间区间；这不是个人成功概率或能力判定。')
            if 'practice_target_score' in row:
                lines.append(f"可选阶段练习目标：{row['practice_target_score']}（+{row['practice_gap']}）；正式目标保留。")
            lines.append(f"证据：{ref['modelVersion'][:24]} / {ref['snapshotRevision'][:24]}（完整版本随反馈记录）")
    if not any('cohort' in r for r in rows):
        lines.append('本次使用 M0：未启用或没有可靠的匹配群体证据。')
    if token and visible:
        lines.append(f'反馈：推荐歌曲 反馈 {token} <序号> 想试试/目标太高/目标太低/不喜欢歌曲/暂时不想练')
    return '\n'.join(lines)
