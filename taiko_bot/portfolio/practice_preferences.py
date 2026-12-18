"""Selection hints over admitted actions; Makina remains the sole settings store."""
from contextlib import closing
from itertools import groupby
from pathlib import Path
import sqlite3
import os

from taiko_bot.makina.adaptive import CONFIG
from taiko_bot.makina.plan_state import settings
from .intensity_material import VERSION as VERSION

DEFAULT = {'focus': '均衡', 'intensity': '均衡'}


def saved(root, player):
    """Read without creating a DB, migrating it or initializing a player's growth."""
    if not root:
        return dict(DEFAULT)
    if os.getenv('TAIKO_DA2_RUN_ID') is not None:
        from taiko_bot.makina.ledger import Ledger
        with Ledger(Path(root) / 'growth.sqlite3').snapshot() as db:
            focus, intensity = settings(db, player)
    else:
        path = Path(root) / 'growth.sqlite3'
        if not path.exists():
            return dict(DEFAULT)
        with closing(sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='practice_preferences'").fetchone():
                return dict(DEFAULT)
            focus, intensity = settings(db, player)
    if focus not in CONFIG['focus'] or intensity not in CONFIG['intensities']:
        raise ValueError('invalid saved practice preferences')
    return dict(focus=focus, intensity=intensity)


def limits(preferences, base):
    """Keep a 16-song Bot sheet, with six seats for the chosen direction."""
    focus = (preferences or DEFAULT)['focus']
    if focus == '均衡':
        return dict.fromkeys(('pb', 'flag', 'specialist', 'crown'), base)
    if focus == '成绩':
        return dict(pb=6, flag=6, specialist=2, crown=2)
    target = {'探索': 'specialist', '专项': 'specialist', '皇冠': 'crown'}[focus]
    result = dict(pb=4, flag=3, specialist=3, crown=3)
    result[target] = 6
    return result


def stage(action):
    """Only explicit assessments have a stage. Unknown is not an intermediate grade."""
    evidence = action.get('evidence') or {}
    details = evidence.get('details') or {}
    fit = details.get('fit') or {}
    band = (details.get('flagChallengeFit') or {}).get('band')
    readiness = ((evidence.get('b4') or {}).get('actionability') or {}).get('readiness')
    if action['kind'] == 'explore_chart':
        return 0
    if fit.get('stage') in ('挑战', '突破') or band == 'Stretch':
        return 2
    if fit.get('stage') == '巩固' or band == 'Comfort':
        return 0
    if fit.get('stage') == '进阶' or band == 'Growth':
        return 1
    if readiness == 'reasonable_stretch':
        return 2
    if readiness == 'ready_now':
        return 0
    return None


def order(rows, preferences, last):
    """Set the practice direction before the shared family allocation."""
    focus = preferences['focus']
    if focus not in ('探索', '专项'):
        return rows
    result = []
    for _, group in groupby(rows, key=lambda a: last.get(a['family'], -1)):
        result.extend(sorted(group, key=lambda a: (a['kind'] == 'explore_chart') != (focus == '探索')))
    return result
