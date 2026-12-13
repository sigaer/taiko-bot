"""Authorized center-only candidate preview and feedback, never a default route."""
import os
from pathlib import Path
import time

from .artifacts import load_pair, cohort_member, require
from .catalog import load
from .feedback import Ledger
from .shadow import compare

ACTIONS = {'想试试': 'ACCEPT', '调整': 'ADJUST', '不想练': 'REJECT', '已尝试': 'ATTEMPT'}
UNAVAILABLE = '本次试点材料不可用，请使用「推荐歌曲 v2」。'


def assurance(row):
    p = row['main']['probability']
    quality = row['prediction']['confidence']
    if p is None or quality == 'low':
        return '把握待验证'
    return '把握较高' if p >= .75 else '有一定把握' if p >= .5 else '有挑战'


def render(rows, session):
    lines = ['提分建议 · 收益按目标判定和连打试算']
    for i, row in enumerate(rows, 1):
        main = row['main']
        label = '鬼' if row['key'][1] == 4 else '里'
        current = f"{row['currentScore']:,}" if row['currentScore'] else '首次挑战预测'
        lines.append(f"{i}. {row['title']}  {label}★{row['chart']['stars']}")
        gain = main['rating']['gain']
        formatted = f'+{gain:.4f}' if gain >= .00005 else '+不足 0.0001'
        lines.append(f"{current} → {main['score']:,}  Rating {formatted}  {assurance(row)}")
        lines.append(row['prediction']['reason'])
        alternatives = [f"{name} {row[k]['score']:,}（+{row[k]['rating']['gain']:.4f}）"
                        for k, name in [('stable', '稳步'), ('stretch', '进阶')] if row[k]]
        if alternatives:
            lines.append('  '.join(alternatives))
    lines.append(f'推荐歌曲 试点 V3 反馈 {session} 序号 想试试／调整 分数／不想练／已尝试')
    return '\n'.join(lines)


def handle(parts, actor, principal, current, songs, storage, verify, history=()):
    directory = os.getenv('TAIKO_V3_BUNDLE')
    pin = os.getenv('TAIKO_V3_APPROVED_SHA256')
    if not directory or not pin or str(actor) not in os.getenv('TAIKO_V3_REVIEWERS', '').split(','):
        return 'V3 试点暂未开放，请使用「推荐歌曲 v2」。'
    at = int(time.time())
    try:
        meta = current['_meta']
        require(meta['source'] == 'wahlap' and str(meta['source_account']) == str(principal)
                and not meta.get('merge_topology') and not meta.get('member_ids'))
        verify()
        ledger = Ledger(storage, actor, principal)
        if parts and parts[0] == '反馈':
            if len(parts) not in (4, 5) or parts[3] not in ACTIONS:
                return '反馈格式为「推荐歌曲 试点 V3 反馈 会话 序号 想试试／调整 分数／不想练／已尝试」。'
            ledger.record(parts[1], int(parts[2]), ACTIONS[parts[3]], at,
                          int(parts[4]) if len(parts) == 5 else None)
            return '已记录。下次查询时会用更新的成绩核对目标。'
        count = int(parts[0]) if parts else 5
        if len(parts) > 1 or not 1 <= count <= 20:
            return '用法为「推荐歌曲 试点 V3 [1～20]」。'
        catalog = load(Path(songs), os.getenv('TAIKO_V3_STRUCTURE'))
        models = load_pair(directory, catalog, at, approval=pin)
        require(cohort_member(principal) != models.reference_fold)
        records = current['songs']
        verify()
        ledger.observe(catalog, records, at)
        pair = compare(catalog, records, models, at, history=history, limit=count, feedback=ledger.preferences(at))
        verify()
        if not pair['candidate']:
            return '暂时没有证据充分的目标，请使用「推荐歌曲 v2」。'
        return render(pair['candidate'], ledger.offer(pair))
    except (KeyError, OSError, TypeError, ValueError, OverflowError):
        return UNAVAILABLE
