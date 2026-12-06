"""Current Bot sheet progress under a verified native lease, with no economic writes."""
from contextlib import closing, nullcontext
from datetime import datetime
import json
from pathlib import Path
import sqlite3

from taiko_bot.runtime.request_timing import phase, trace_sqlite

from . import candidates, receipt_goals
from .continuous_targets import key
from .practice_progress import advance_rows, attach_facts, projection
from .reward_weeks import week_start
from .weekly_budget import week_value


def _targets(conn, grant, receipt, ids, context, now):
    start = int(datetime.fromisoformat(receipt['at']).timestamp())
    if start > now:
        return []
    result = []
    for spec in context['pool']:
        action = spec.get('action') or {}
        if (spec['category'] in ('commission', 'discovery', 'replay') or action.get('actionId') not in ids
                or action.get('batchId') != receipt['batch']):
            continue
        baseline = context['observations'][spec['chart']]
        result.append(dict(spec=spec, goal_key=key(spec), started_at=start, baseline=baseline,
                           observation=baseline, facts=set(), status='offered', sheet_action=action))
    if not result or conn is None:
        return result
    by_key = {row['goal_key']: row for row in result}
    marks = ','.join('?' for _ in by_key)
    persisted = []
    for found in conn.execute(f'SELECT * FROM practice_target WHERE player=? AND goal_key IN ({marks})',
                              (grant.player_id, *by_key)):
        row = by_key[found['goal_key']]
        # The same goal can appear on multiple sheets. Its frozen baseline
        # and original start survive a later exposure.
        row.update(dict(found))
        row['spec'] = json.loads(row['spec'])
        persisted.append(row)
    attach_facts(conn, grant.player_id, week_start(now), persisted)
    if persisted and conn.execute("SELECT 1 FROM sqlite_master WHERE name='practice_pending_goal'").fetchone():
        pending = {item[0] for item in conn.execute('SELECT target FROM practice_pending_goal WHERE player=?',
                                                    (grant.player_id,))}
        for row in persisted:
            if row['id'] in pending:
                row['observation'] = row['baseline']
    # A newly delivered target may have no Makina row yet. Its observation
    # must start at its delivery baseline, even if that chart already paid.
    slots = dict(conn.execute('SELECT chart,slot FROM weekly_reward_opportunity WHERE player=? AND week=?',
                              (grant.player_id, week_start(now))))
    for row in result:
        row['slot'] = slots.get(row['spec']['chart'])
    return result


def read(grant, growth_path, batch_id, ids, now):
    grant.verify()
    receipt = grant._batch.held_receipt() if grant._batch else None
    if not receipt or receipt['batch'] != batch_id:
        return {}
    expected = json.loads(receipt['actions'])
    if not set(ids) <= set(expected):
        return {}
    context = json.loads(receipt['growth']) if receipt['growth'] else None
    if context and (context.get('version') != 1 or context.get('batch') != batch_id or context.get('actions') != expected
                    or context.get('player') != grant.player_id or context.get('binding') != grant.binding_observation
                    or context.get('source') != grant.source):
        return {}
    path = Path(growth_path)
    full = False
    with (closing(sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True))
          if path.is_file() else nullcontext(None)) as conn:
        ready = False
        if conn is not None:
            conn.row_factory = sqlite3.Row
            trace_sqlite(conn)
            conn.execute('BEGIN')
            ready = conn.execute("SELECT 1 FROM sqlite_master WHERE name='practice_target'").fetchone()
        rows = _targets(conn if ready else None, grant, receipt, ids, context, now) if context else []
        if ready and conn.execute('SELECT 1 FROM weekly_reward_budget WHERE player=? AND week=?',
                                  (grant.player_id, week_start(now))).fetchone():
            policy, used, _ = week_value(conn, grant.player_id, week_start(now))
            full = used >= policy.opportunities
        missing = set(ids) - {r['sheet_action']['actionId'] for r in rows}
        extra = receipt_goals.missing(grant, batch_id, missing, week_start(now), conn, full=full)
    with phase('makina.held_score_projection'):
        advance_rows(grant, rows, now)
    with phase('makina.held_action_validity'):
        statuses = candidates.action_statuses(grant, [row['spec']['action'] for row in rows]) if rows else {}
    validity = [candidates.invalid_reason(r['spec'], grant, statuses) for r in rows]
    result = {row['sheet_action']['actionId']: projection(row, full=full, publication=grant.publication_id,
                                                         validity=reason, grant=grant)
              for row, reason in zip(rows, validity)}
    result.update((action, progress) for action, (_, progress) in extra.items())
    grant.verify()
    return result
