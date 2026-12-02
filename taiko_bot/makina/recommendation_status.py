"""Read only the current owner's task progress for recommendation navigation."""
from pathlib import Path
import sqlite3
from time import time

from .engine import week_start


def summary(root, player, action_ids):
    path = Path(root) / 'growth.sqlite3'
    if not path.is_file() or not action_ids:
        return '推荐目标可加入真希奈周计划，点击「同步任务」查看。'
    try:
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=2) as conn:
            conn.execute('PRAGMA query_only=ON')
            marks = ','.join('?' for _ in action_ids)
            rows = dict(conn.execute(f"""SELECT status,COUNT(*) FROM mission WHERE player=? AND week=?
                AND json_extract(spec,'$.action.actionId') IN ({marks}) AND status IN ('accepted','completed')
                GROUP BY status""", (player, week_start(int(time())), *action_ids)))
        return f"真希奈 · 这批推荐：进行中 {rows.get('accepted', 0)} 项，已完成 {rows.get('completed', 0)} 项。"
    except (OSError, sqlite3.Error):
        # The existing recommendation reply remains available when its optional
        # growth status cannot be read. This never creates or migrates the DB.
        return '点击「真希奈任务」查看对应成长计划。'
