"""Preserve source observation bounds and field presence alongside freshly fetched scores."""
from datetime import datetime
import re

from bs4 import BeautifulSoup
from .parser import parse_score_detail
from taiko_bot.portfolio.outcomes import CUMULATIVE, row_chart_id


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


def _explicit_counters(html, detail):
    # Core intentionally maps missing HTML to zero for legacy callers. Keep
    # that score output; attest only explicit, unambiguous counter nodes.
    dom = BeautifulSoup(html, 'html.parser')
    fields = []
    for field in ('stage_cnt', 'high_score', 'clear_cnt', 'full_combo_cnt', 'dondaful_combo_cnt'):
        selector = '.dondaful_combo_cnt, .dondafull_combo_cnt' if field == 'dondaful_combo_cnt' else '.' + field
        nodes = dom.select(selector)
        if len(nodes) != 1:
            continue
        match = re.fullmatch(r'([0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:回|点)?', nodes[0].get_text(strip=True))
        attr = 'score' if field == 'high_score' else field
        if match and int(match[1].replace(',', '')) == getattr(detail, attr):
            fields.append(field)
    if detail.badge and len(dom.select('.scoreDetailStatus .best_score_icon[src]')) == 1:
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
