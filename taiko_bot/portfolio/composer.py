"""Select each module independently and group the selected goals by chart."""
from collections import defaultdict

from taiko_bot.recommendation_pilot.actionability import compose_priority
from .contracts import QUOTAS, RecommendationPortfolio, plain


def completed(action, chart):
    if action.module == "crown":
        from .crown import FIELDS, is_completed
        if action.kind in FIELDS:
            return is_completed(action.kind, chart.record)
    rule = action.lifecycle
    if not rule.field or rule.threshold is None:
        return False
    value = chart.record.get(rule.field)
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    return type(value) is int and value >= rule.threshold


def priority(actions):
    """Apply the original B4 contract on precisely the visible goals of each module."""
    by_module = defaultdict(list)
    for action in actions:
        if action.evidence.b4:
            row = plain(action.evidence.b4)
            row['portfolioChart'] = action.chart_id
            by_module[action.module].append(row)
    return {(module, row['portfolioChart']): row['actionability']['readiness']
            for module, rows in by_module.items()
            for row in compose_priority(rows, limit=len(rows))}


def compose(snapshot, modules=None):
    if modules is None:
        from . import pb, flag, specialist, crown
        modules = (pb, flag, specialist, crown)
    charts = {c.chart_id: c for c in snapshot.charts}
    if len(charts) != len(snapshot.charts):
        raise ValueError("conflicting chart identity")
    selected, seen_pairs, repeats, diagnostics = [], set(), [], {}
    for plugin in modules:
        result = plugin.generate(snapshot)
        name = result.module
        if name not in QUOTAS or name in diagnostics:
            raise ValueError("invalid or repeated module")
        families, eligible = set(), []
        for action in result.candidates:
            if action.module != name or action.chart_id not in charts:
                raise ValueError("module action outside its snapshot")
            chart = charts[action.chart_id]
            if completed(action, chart):
                continue
            pair = (action.chart_id, action.kind)
            if pair in seen_pairs:
                repeats.append({'module': name, 'chart_id': action.chart_id, 'kind': action.kind})
                continue
            if chart.family in families:
                continue
            seen_pairs.add(pair)
            families.add(chart.family)
            eligible.append(action)
            if len(eligible) == QUOTAS[name]:
                break
        selected.extend(eligible)
        a_group = priority(eligible)
        ready = sum(v == 'ready_now' for v in a_group.values())
        weak_count = len({action.chart_id for action in eligible if action.weak_dimensions})
        diagnostics[name] = dict(module_details=result.diagnostics, available=len(result.candidates),
                                 filled=len(eligible), quota=QUOTAS[name], weak_charts=weak_count,
                                 weak_shortfall=max(0, 3-weak_count) if name == 'specialist' else 0,
                                 b4_ready=ready, b4_a=len(a_group),
                                 b4_status=('Passed' if ready * 2 >= len(a_group) else 'Pending')
                                 if a_group else 'No A actions')
    if set(diagnostics) != set(QUOTAS):
        raise ValueError("all four modules are required")
    by_chart = defaultdict(list)
    for action in selected:
        by_chart[action.chart_id].append(action.module)
    return RecommendationPortfolio(snapshot, tuple(selected), dict(
        modules=diagnostics, duplicate_pairs_removed=repeats,
        shared_cards={cid: names for cid, names in by_chart.items() if len(names)>1}))


def action_cards(portfolio):
    charts = {c.chart_id: c for c in portfolio.snapshot.charts}
    cards = {}
    ranks = defaultdict(int)
    for action in portfolio.actions:
        chart = charts[action.chart_id]
        card = cards.setdefault(chart.chart_id, dict(chart_id=chart.chart_id, title=chart.title,
                                course=chart.course, stars=chart.stars, goals=[]))
        ranks[action.module] += 1
        card['goals'].append(dict(plain(action), rank=ranks[action.module]))
    return list(cards.values())
