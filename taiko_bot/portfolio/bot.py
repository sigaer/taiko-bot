"""Read an explicitly enabled, authorized, Publication-bound portfolio."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re

from taiko_bot.recommendation_pilot.actionability import compose_priority
from taiko_bot.recommendation_pilot.bot import _safe_title
from taiko_bot.recommendation_pilot.cohort import catalog_revision
from .acceptance import digest

LABELS = {'pb':'PB', 'flag':'FLAG', 'specialist':'专项', 'crown':'皇冠'}
COURSES = {1:'简单', 2:'普通', 3:'困难', 4:'鬼', 5:'里'}
PUBLIC_FILES = ('song_data.json', 'song_data_raw.json', 'rating_structured_with_ids.json',
                'taiko_goku_onis.json','constants_id_v2.csv')
SCHEMA = 'bot-r2.0-portfolio/1'


def catalog_stamp(songs):
    from da2 import catalog
    if catalog.run_id():
        return catalog.revision()
    return catalog_revision({n: songs/n for n in PUBLIC_FILES})


def request_for(text, aliases):
    matched = re.fullmatch(rf'(?:{aliases})\s*(PB|FLAG|专项|皇冠)?\s*(?:第([1-9][0-9]?)页)?\s*',
                           text.strip(), re.IGNORECASE)
    if matched:
        key = (matched[1] or '').upper()
        return next((m for m, label in LABELS.items() if key == label), None), int(matched[2] or 1)
    return None


def valid_evidence(cards, now):
    for card in cards:
        for goal in card['goals']:
            evidence = goal['evidence']
            deadline = evidence.get('details',{}).get('evidenceValidUntil')
            if deadline and now > datetime.fromisoformat(deadline):
                return False
            if evidence.get('b4'):
                deadline = evidence['details'].get('b4ValidUntil')
                if not deadline or now > datetime.fromisoformat(deadline):
                    return False
    return True


def page_priority(cards):
    # A merged card may carry independently graded actions from different modules.
    priority = {}
    for module in LABELS:
        rows = [dict(g['evidence']['b4'], portfolioChart=c['chart_id'])
                for c in cards for g in c['goals'] if g['module']==module and g['evidence'].get('b4')]
        for classified in compose_priority(rows, limit=len(rows)):
            priority[module,classified['portfolioChart']] = classified['actionability']['readiness']
    return priority


def render(bundle, module, page):
    from taiko_application.query.constant import PaginationContext, paginate_rows
    cards = []
    for card in bundle['cards']:
        goals = [g for g in card['goals'] if module is None or g['module'] == module]
        if goals:
            cards.append(dict(card, goals=goals))
    if module:
        cards.sort(key=lambda card: card['goals'][0]['rank'])
    visible, page, pages = paginate_rows(PaginationContext(cards, page, 5))
    priorities = page_priority(visible)
    command = '推荐歌曲' + (' ' + LABELS[module] if module else '')
    lines = [f"{command} · {len(cards)} 张谱面 · 第{page}/{pages}页"]
    if not cards:
        lines.append('暂时没有适合的练习曲' if module == 'specialist' else '暂时没有合适的目标')
    for card in visible:
        lines.append(f"{_safe_title(card['title'])} · {COURSES[card['course']]} ★{card['stars']}")
        for g in card['goals']:
            if g['module'] == 'specialist':
                from .presentation import _practice
                lines.append('  专项与探索 · ' + _practice(g))
                continue
            ready = priorities.get((g['module'], card['chart_id']))
            hint = {'ready_now':' · 现在可试', 'reasonable_stretch':' · 进阶目标'}.get(ready, '')
            lines.append(f"  {LABELS[g['module']]} · {g['status']} → {g['goal']}{hint}")
            if g['module'] == 'flag' and g.get('target') is not None:
                lines.append(f"  正式分数线 {g['target']:,} 分")
            if g.get('challenge') is not None:
                lines.append(f"  可选挑战 {g['challenge']:,} 分")
    if page < pages:
        lines.append(f"下一页请发送「{command} 第{page+1}页」。")
    if not module:
        lines.append('分项查看：推荐歌曲 PB / FLAG / 专项 / 皇冠')
    return '\n'.join(lines)


def handle(request, private, current, songs, verify, location):
    verify()
    if private.current_failure or private.provenance.representation != 'native-publication':
        return '暂时没有合适的目标'
    path = Path(location)
    principal = private.authorized_target.user_id
    if path.is_dir():
        path = path/(digest(principal)+'.json')
    try:
        bundle = json.loads(path.read_bytes())
        before = catalog_stamp(songs)
        if (bundle['schema'] != SCHEMA or bundle['principal'] != principal or
                bundle['publication_view'] != private.provenance.current_view or
                bundle['fingerprint'] != digest(current) or bundle['catalog_revision'] != before):
            return '暂时没有合适的目标'
        relevant = [dict(c,goals=[g for g in c['goals'] if not request[0] or g['module']==request[0]])
                    for c in bundle['cards']]
        if not valid_evidence(relevant, datetime.now(timezone.utc)):
            return '暂时没有合适的目标'
        message = render(bundle, *request)
        if before != catalog_stamp(songs):
            return '曲库已更新，请重新查询。'
    except (OSError, KeyError, ValueError, TypeError):
        return '暂时没有合适的目标'
    verify()
    return message


def configured_request(text, aliases, profile):
    location = os.getenv('TAIKO_R20_PORTFOLIO')
    if location and profile == 'center':
        request = request_for(text, aliases)
        if request is not None:
            return request, location
    return None
