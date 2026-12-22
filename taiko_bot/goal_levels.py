"""The three goal levels and the gold line, shared by Makina and the recommendation sheet.

Both read a goal's own frozen card, so a delivered goal keeps its level and its
gold line for as long as it exists.
"""

LEVELS = ('daily', 'growth', 'stretch')
LABELS = {'daily': '轻松', 'growth': '适当', 'stretch': '挑战'}
GOLD = '金合格'

FULL_SCORE = 1_000_000
_EASY = frozenset(('light_pb', 'explore_chart'))
_HARD = frozenset(('challenge_pb', 'full_combo', 'dondaful_combo', 'flag_goku'))
# The badge a crown goal has to come with. A full-perfect crown is gold by itself.
CROWN_BADGES = {'clear': 5, 'full_combo': 7}


def level(card):
    """card is the frozen display card: kind, trainingStage and readiness."""
    kind, stage = card.get('kind'), card.get('trainingStage')
    if kind in _EASY:
        return 'daily'
    if kind in _HARD or stage in ('挑战', '突破') or card.get('readiness') == 'reasonable_stretch':
        return 'stretch'
    return 'daily' if stage == '巩固' else 'growth'


def gold_score(card):
    """Two fifths of the way from the goal's score line to 1,000,000, rounded up to a hundred."""
    target = card.get('target')
    if card.get('module') not in ('pb', 'flag') or type(target) is not int or target <= 0:
        return None
    if target >= FULL_SCORE:
        return target
    return min(FULL_SCORE, (target * 3 + FULL_SCORE * 2 + 499) // 500 * 100)


def gold_condition(card):
    """What to do for gold, short enough to stand beside a goal. Empty when there is none."""
    kind = card.get('kind')
    if kind == 'explore_chart':
        return ''
    if card.get('module') == 'specialist':
        return '刷新最佳'
    if card.get('module') == 'crown':
        return {'clear': '金雅以上', 'full_combo': '紫雅以上', 'dondaful_combo': '达成即得'}.get(kind, '')
    score = gold_score(card)
    if score is None:
        return ''
    return '达成即得' if score == card['target'] else f'{score:,} 分'
