"""Preserve source observation bounds and field presence alongside freshly fetched scores."""
from datetime import datetime
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from sakura_taiko_core.parser.hiroba import BADGE_NAME_TO_RANK
from .parser import parse_score_detail
from taiko_bot.portfolio.outcomes import CUMULATIVE, row_chart_id

_CLASSES = {field: field for field in CUMULATIVE if field != 'best_score_rank'}
_CLASSES['dondafull_combo_cnt'] = 'dondaful_combo_cnt'
_COUNTERS = ', '.join('.' + name for name in _CLASSES)
_VALUE = re.compile(r'([0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(回|点)?')


def observation_start():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def parse_observed_detail(html, song, level, started_at):
    detail = parse_score_detail(html, song, level)
    if detail is None:
        return None
    try:
        fields = _explicit_counters(html, detail)
    except (ValueError, TypeError, RecursionError):
        # Optional provenance must never drop an otherwise valid source score.
        fields = []
    return detail, dict(started_at=started_at, required_counters=fields)


def _independent_nodes(dom):
    """Only one counter per source value, including the legacy DF spelling."""
    nodes = dom.select(_COUNTERS)
    identifiers = {id(node) for node in nodes}
    found = {}
    for node in nodes:
        names = {_CLASSES[name] for name in node.get('class', ()) if name in _CLASSES}
        if len(names) != 1 or any(id(parent) in identifiers for parent in node.parents):
            return {}
        field, = names
        if field in found:
            return {}
        found[field] = node
    return found


def _badge_matches(status, badge):
    rank = BADGE_NAME_TO_RANK.get(badge)
    icons = status.select('.best_score_icon')
    if not rank or len(icons) != 1 or 'crown' in icons[0].get('class', ()):
        return False
    # The shared parser may recognise a token anywhere in src. A query
    # string or a second, conflicting token cannot certify a rank.
    name = urlsplit(icons[0].get('src', '')).path.rsplit('/', 1)[-1]
    return bool(re.fullmatch(fr'best_score_rank_{rank}_640(?:\.\w+)?', name))


def _explicit_counters(html, detail):
    # Core intentionally maps missing HTML to zero for legacy callers. Keep
    # that score output; attest only explicit, unambiguous counter nodes.
    dom = BeautifulSoup(html, 'html.parser')
    status = dom.select('.scoreDetailStatus')
    if len(status) != 1 or len(status[0].select('.crown')) != 1:
        return []
    fields = []
    for field, node in _independent_nodes(dom).items():
        # Separate number fragments must not become one larger value.
        # Individually wrapped units and comma groups are unambiguous.
        text = node.get_text(' ', strip=True)
        if re.search(r'[0-9]\s+[0-9]', text):
            continue
        match = _VALUE.fullmatch(re.sub(r'\s+', '', text))
        unit = '点' if field == 'high_score' else '回'
        attr = 'score' if field == 'high_score' else field
        if match and match[2] in (None, unit) and int(match[1].replace(',', '')) == getattr(detail, attr):
            fields.append(field)
    if _badge_matches(status[0], detail.badge):
        fields.append('best_score_rank')
    return [k for k in CUMULATIVE if k in fields]


def after_commit(root, player, userdata, observations):
    """Retained locked rows are different objects from the freshly parsed rows."""
    fresh = {id(row): observations.get((row['song_no'], row['level'])) for row in userdata['songs']}

    def persist(manifest, retained):
        from taiko_bot.makina.hiroba_receipts import write_proofs
        proofs = {row_chart_id(row): fresh[id(row)] for row in retained if fresh.get(id(row))}
        write_proofs(root, player, manifest, retained, proofs)

    return persist
