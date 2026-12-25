"""Every page a player can open, grouped by what they want to do. Home keeps only the frequent ones."""
from .presentation import menu as view
from .qq import Command

PAGES = {'更多': 'menu'}
LAYOUTS = {'menu': view.draw}
render = view.render


def parse(tail):
    return Command('更多') if tail in ('更多', '菜单', '全部功能') else None


def attach(conn, grant, state, command, now):
    return True


def project(data, state, catalog):
    return view.GROUPS
