"""Player-facing standing when a goal's historical completion cannot be certified.

This is a display projection, never a completion fact or reward entitlement.
"""


def unverified_label(goal, current):
    """Describe only a trusted current measurement against the frozen goal."""
    if type(current) is not int or current < 0:
        return '继续练习'
    rule = goal.get('lifecycle') or {}
    field, threshold = rule.get('field'), rule.get('threshold')
    if type(threshold) is not int or threshold <= 0:
        return '继续练习'
    module = goal.get('module')
    if module == 'pb' and field == 'high_score':
        reached = current >= threshold
    elif module == 'flag' and field == 'best_score_rank' and 2 <= threshold <= 8 and current <= 8:
        reached = current >= threshold
    elif module == 'crown' and threshold == 1 and current <= 3:
        target = {'clear_cnt': 1, 'full_combo_cnt': 2, 'dondaful_combo_cnt': 3}.get(field)
        reached = target is not None and current >= target
    else:
        reached = False
    return '当前已达标' if reached else '继续练习'
