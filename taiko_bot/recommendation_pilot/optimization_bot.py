"""Explicit R1.1 namespace, leaving the older pilot's M1/M2/M3 unchanged."""
from .bot import parse_request, render


def parse_optimization_request(tail):
    parts = tail.split()
    if parts[:2] != ['试点', 'R1.1']:
        raise ValueError('用法：推荐歌曲 试点 R1.1 M0/M1/M2/M3 综合/冲分/皇冠/专项/自由探索')
    return parse_request(' '.join(['试点', *parts[2:]]))


def render_optimization(rows, request, *, token=None):
    from .actionability import compose_priority
    text = render(rows, request, token=token)
    text = text.replace('推荐试点 ', '推荐试点 R1.1 ', 1)
    start = (request.page - 1) * 5
    visible = rows[start:start + 5]
    # Recompose each page after actual visibility, never inherit a whole-list gate.
    priority = compose_priority(visible, limit=5)
    ready = sum(r['actionability']['readiness'] == 'ready_now' for r in priority)
    extra = [f'A 优先尝试：{len(priority)}首（Ready-Now {ready}首；表示证据支持现在尝试，不保证成功）。']
    if not priority:
        extra.append('本页没有通过专用证据门槛的 A 组；保留原候选供对照。')
    visible_indices = {(r['song_id'], r['level']): i for i, r in enumerate(visible, start + 1)}
    for row in priority:
        index = visible_indices[(row['song_id'], row['level'])]
        state = '现在可尝试' if row['actionability']['readiness'] == 'ready_now' else '有界挑战'
        target = row.get('suggestedTargetScore', row.get('target_score'))
        action = str(target) if target is not None else {'full_combo': 'FC', 'dondaful_combo': 'DF'}.get(row['action']['subtype'], '本页所示具体动作')
        extra.append(f'A · 原序号{index} · {state} · 主动作：{action}')
    for i, row in enumerate(visible, start + 1):
        fit = row.get('sixDimensionMatch')
        if fit:
            extra.append(f"{i}. 在 best20 参考精度下，最高维度需求/实绩比 {fit['worstRatio']:.2f}；六维匹配不是目标可达证明。")
        tiers = row.get('targetTiers')
        if tiers:
            extra.append(f"{i}. 本次主动作：尝试 {row['suggestedTargetScore']}（+{row['suggestedTargetScore'] - row['score']}）；上方原目标保留作对照。")
            labels = [('daily', 'Daily 日常练习'), ('progress', 'Progress 进步里程碑'), ('stretch', 'Stretch 挑战里程碑')]
            extra.append(f"{i}. " + '；'.join(f"{label}：{tiers[key]}（+{tiers[key] - row['score']}）" if tiers[key] is not None
                else f'{label}：证据不足' for key, label in labels))
    extra.append('群体分位是横截面 PB 参考，不是下次演奏分数；阶段目标保留个人估计来源，未经真实效果验证。')
    return text + '\n' + '\n'.join(extra)


def prepare_comparison(rows, *, artifact, rating_position, catalog_revision, as_of):
    """Runtime bridge deliberately abstains until the authority contract is supplied.

    Never interprets native song:course keys as canonical proof. Do not perform
    extra catalog/player reads when no verified evidence provider is registered.
    """
    from .optimization import run_optimization
    return run_optimization(rows, artifact=artifact, rating_position=rating_position,
        catalog_revision=catalog_revision, bindings={}, contexts={}, as_of=as_of)
