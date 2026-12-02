"""QQ text commands and formatting. No storage or adapter dependencies."""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import re
from zoneinfo import ZoneInfo


ROUTE = re.compile(r'^/?(?:我的\s*(?:Makina|真希奈)|Makina|真希奈)(?:\s.*)?$', re.I)
PREFIX = re.compile(r'^/?(?:我的\s*)?(?:Makina|真希奈)', re.I)
TRACKS = {'replay': '谱面回访', 'discovery': '新谱探索', 'score_growth': 'PB / FLAG 突破',
          'specialist': '专项训练', 'crown': '皇冠晋级', 'commission': '推荐歌曲委托'}
STATUS = {'offered': '待接受', 'accepted': '进行中', 'completed': '已完成',
          'abandoned': '已放弃', 'invalid': '已失效', 'replaced': '已替换', 'expired': '已到期'}
ZONE = ZoneInfo('Asia/Shanghai')
PAGE_SIZE = 6
HELP = """真希奈 · 指令手册
「我的Makina」或「我的真希奈」打开主页。
「真希奈 成长」「真希奈 羁绊」查看养成进度。
「真希奈 周计划」「真希奈 任务 2」「真希奈 委托」查看计划或翻页。
「真希奈 详情 12」「真希奈 接受 12」「真希奈 放弃 12」操作指定编号。
完成游玩、成绩源更新后，发送「真希奈 结算」核验证据。
「真希奈 奖励」「真希奈 历史 2」查看流水。周一零时换周，宽限 24 小时。"""


@dataclass(frozen=True)
class Command:
    page_name: str
    verb: str = 'view'
    number: int | None = None
    page: int = 1


def parse(text):
    text = text.strip()
    if not ROUTE.fullmatch(text):
        return None
    tail = PREFIX.sub('', text, count=1).strip()
    if tail in ('', '主页', '成长', '羁绊', '周计划', '帮助', '状态'):
        return Command(tail or '主页')
    if tail == '结算':
        return Command(tail, 'settle')
    match = re.fullmatch(r'(任务|委托|奖励|历史)(?:\s+(?:第)?([1-9][0-9]{0,5})(?:页)?)?', tail)
    if match:
        return Command(match[1], page=int(match[2] or 1))
    match = re.fullmatch(r'(详情|接受|放弃)\s+#?([1-9][0-9]{0,15})', tail)
    if match:
        return Command(match[1], {'详情': 'view', '接受': 'accept', '放弃': 'abandon'}[match[1]], int(match[2]))
    return Command('用法')


@dataclass(frozen=True)
class Reply:
    text: str
    # (batchId, actionId) only for recommendation goals printed in THIS message.
    shown: tuple = ()
    controls: tuple = ()


def clean(value, limit=90):
    return ' '.join(str(value).split())[:limit]


def day(ts):
    return datetime.fromtimestamp(ts, ZONE).strftime('%m-%d')


def _growth(p):
    needed = p['level_needed']
    progress = '已满级' if needed is None else f"{p['level_progress']}/{needed} EXP"
    return f"等级 Lv.{p['level']}　{progress}\n累计 EXP {p['exp']} · 星砂 {p['sand']}"


def _bond(p):
    needed = p['bond_needed']
    progress = '已满级' if needed is None else f"本级 {p['bond_progress']}/{needed}"
    return f"羁绊 Lv.{p['bond_level']}　{progress}\n累计羁绊 {p['bond']}"


def _week(c):
    paid = f"已领 T{c['paid_tiers']}" if c['paid_tiers'] else '尚未领档'
    return (f"{day(c['start'])} 至 {day(c['end'] - 1)} · 周成长 {c['normalized_growth']}/100\n"
            f"任务与多样性 {c['raw_earned']}/{c['raw_cap']} 点（初始上限 {c['original_cap']}）"
            f" · {paid}")


def _pages(command, total):
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    return f"第 {command.page}/{pages} 页" if command.page <= pages else f"这一页没有记录，共 {pages} 页。"


def _mission(row, show_goal, visible, shown):
    spec = row['spec']
    status = STATUS.get(row['status'], row['status'])
    head = f"#{row['id']} {TRACKS[spec['category']]} · {status}"
    # A list of task IDs is not a recommendation exposure. When the full target is
    # shown, bind the receipt to the owner projection for this exact Publication.
    if not show_goal:
        return head
    action = spec.get('action') or {}
    title = clean(spec.get('title') or spec['chart'])
    goal = clean(spec['goal'])
    ref = (action.get('batchId'), action.get('actionId'))
    if ref in visible and spec['goal'] == action.get('goal'):
        shown.append(ref)
    elif action and ref not in visible:
        goal += '（签发时的目标）'
    course = spec['chart'].rsplit(':', 1)[-1]
    level = {'1': '简单', '2': '普通', '3': '困难', '4': '鬼', '5': '里'}.get(course, course)
    return f"{head}\n{title}〔{level}〕 · {goal}"


def _mission_notes(spec):
    lines = []
    action = spec.get('action')
    if action:
        label = {'pb': 'PB', 'flag': 'FLAG', 'specialist': '专项', 'crown': '皇冠'}[action['module']]
        if spec['category'] in ('replay', 'discovery'):
            lines.append(f'选曲来源：推荐歌曲 · {label}。')
        else:
            lines.append(f'推荐来源：推荐歌曲 · {label}，沿用原推荐目标。')
    if spec['category'] == 'replay' or spec.get('behavior_category') == 'specialist':
        condition = '接受后再游玩此谱面 1 次'
    elif spec['category'] == 'discovery':
        condition = '接受后首次游玩此谱面'
    else:
        condition = '接受后达到上方目标'
    lines.append(f'完成条件：{condition}，同步成绩后结算。')
    return '\n'.join(lines)


def render(command, data, visible=()):
    page = command.page_name
    p, c, rows = data['profile'], data['cycle'], data['missions']
    if page == '主页':
        return Reply('真希奈 · 角色主页\n' + _growth(p) + '\n' + _bond(p) +
                     '\n' + _week(c) + '\n今天想练哪首？发送「真希奈 周计划」或「真希奈 帮助」。')
    if page in ('成长', '羁绊'):
        body = _growth(p) if page == '成长' else _bond(p) + '\n宽限结束后按本周有证据的行为类别结算。'
        return Reply(f'真希奈 · {page}\n' + body)
    if page in ('周计划', '状态'):
        counts = Counter(r['spec']['category'] for r in rows if r['status'] not in ('invalid', 'replaced'))
        tracks = '\n'.join(f'{label}　{str(counts[k]) + " 项" if counts[k] else "暂无可核验目标"}'
                           for k, label in TRACKS.items())
        quality = {'full': '开放 T1–T5', 'limited': '开放 T1–T4', 'insufficient': '本周只累计成长记录与羁绊'}
        return Reply('本周成长计划\n' + _week(c) + '\n' + quality[c['cycle_quality']] +
                     f" · 多样性 {c['variety_points']}/{c['variety_cap']} 点\n" + tracks +
                     '\n发送「真希奈 任务」查看编号。')
    if page in ('任务', '委托'):
        listed = [r for r in rows if r['status'] != 'replaced' and (page == '任务' or r['spec']['category'] == 'commission')]
        lines = [f'真希奈 · {page}　{_pages(command, len(listed))}']
        start = (command.page - 1) * PAGE_SIZE
        shown = []
        for r in listed[start:start + PAGE_SIZE]:
            lines.append(_mission(r, True, visible, shown))
        if not listed:
            lines.append('这一周还没有可核验的推荐目标。推荐材料可用后会自动更新。')
        lines.append('用「真希奈 详情 编号」查看目标和接受方式。')
        return Reply('\n'.join(lines), tuple(dict.fromkeys(shown)))
    if page in ('详情', '接受', '放弃'):
        row = next((r for r in rows if r['id'] == command.number), None)
        if not row:
            return Reply('本周没有这个任务编号。发送「真希奈 任务」查看当前计划。')
        shown = []
        body = _mission(row, page == '详情', visible, shown)
        if page == '详情':
            body += f"\n谱面 ID：{row['spec']['chart']}"
            body += '\n' + _mission_notes(row['spec'])
            body += f"\n基础成长 {row['base_points']} 点，实际按周上限及同谱差额计入。"
            body += '\n按接受时的成绩建立基线。'
            if row['status'] == 'offered':
                body += f"发送「真希奈 接受 {row['id']}」。"
            if row.get('reason'):
                body += f"\n核验记录：{clean(row['reason'])}"
            if row.get('grade'):
                body += f" · 证据 {row['grade']}"
        if data['notice']:
            body += '\n' + data['notice']
        return Reply(body, tuple(shown))
    if page == '结算':
        return Reply('真希奈 · 结算\n' + data['notice'] + '\n' + _week(c) + '\n' + _growth(p))
    if page == '奖励':
        total = data['rewards_total']
        lines = [f'奖励流水（本周）　{_pages(command, total)}', _week(c)]
        for row in data['rewards']:
            if row['mission_id']:
                lines.append(f"{day(row['at'])} 任务 #{row['mission_id']}　原始成长 +{row['raw']} 点")
            else:
                label = f"T{row['tier']}" if row['tier'] else '羁绊'
                lines.append(f"{day(row['at'])} {label}　EXP +{row['exp']} · 星砂 +{row['sand']} · 羁绊 +{row['bond']}")
        if not total:
            lines.append('本周尚无入账。')
        return Reply('\n'.join(lines))
    lines = [f"成长历史　{_pages(command, data['history_total'])}"]
    for row in data['history']:
        mission = f" #{row['mission_id']}" if row['mission_id'] else ''
        lines.append(f"{day(row['at'])}{mission} {clean(row['reason'] or row['kind'])}")
    if not data['history_total']:
        lines.append('还没有成长记录。')
    return Reply('\n'.join(lines))
