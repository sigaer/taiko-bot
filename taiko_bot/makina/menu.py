"""The directory and home submenus. Opening a menu never requests a new sheet."""
import json

from .presentation import menu as view
from .qq import Command

PAGES = {'更多': 'menu'}
LAYOUTS = {'menu': view.draw}
render = view.render


def parse(tail):
    if tail in ('更多', '菜单', '全部功能', '更多玩法'):
        return Command('更多')
    if tail in (*view.MENUS, '挑首歌', '羁绊故事', '回忆相册'):
        return Command('更多', preference=tail)


def attach(conn, grant, state, command, now):
    page = command.preference
    data = dict(page=page)
    if page == '挑首歌':
        from .practice_choices import choices
        rows = choices(conn, grant, now, grant.display_charts, 1)['rows']
        if len(rows) > 3:
            # Order only already-verified choices. A home receipt never supplies an action:
            # each new selection still requires this menu's own delivery and list snapshot.
            visit = conn.execute("SELECT reference FROM makina_visit WHERE player=? AND page='主页' "
                                 "AND kind='visit' AND delivered_at<=? ORDER BY delivered_at DESC,id DESC LIMIT 1",
                                 (grant.player_id, now)).fetchone()
            if visit:
                featured = json.loads(visit[0]).get('events', ())
                rows.sort(key=lambda row: row['play'] not in featured)
        data['recent'] = rows[:3]
    elif page == '羁绊故事':
        from .relationship import hints
        data['stories'] = [h for h in hints(conn, grant, state, now) if h.command.startswith('makina 故事 ')]
    elif page == '回忆相册':
        from . import chapters, keepsakes
        player = grant.player_id
        memory = keepsakes.on_this_day(conn, player, now, 1) or keepsakes.latest(conn, player, 1)
        if memory:
            data['memory'] = (keepsakes.title(memory[0]), f'makina 回忆卡 {memory[0].number}')
        data['chapters'] = [h for h in chapters.hints(conn, grant, state, now) if h.label == '季度纪念卡']
    return data


def project(data, state, catalog):
    return view.directory(data, catalog)
