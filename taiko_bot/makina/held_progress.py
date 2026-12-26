"""Current Bot sheet progress under a verified native lease, with no economic writes."""
from contextlib import closing, nullcontext
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import os

from taiko_bot.runtime.request_timing import phase, trace_sqlite

from . import candidates, evidence, receipt_goals, sheet_evidence
from .continuous_targets import key
from .practice_progress import advance_rows, can_follow, exposures, projection, read_baseline
from .reward_weeks import week_start
from .weekly_budget import week_value


def _targets(conn, grant, receipt, ids, context, now):
    start = int(datetime.fromisoformat(receipt['at']).timestamp())
    if start > now or conn is None:
        return []
    by_key = {}
    for spec in context['pool']:
        action = spec.get('action') or {}
        if (not receipt_goals.is_sheet_goal(spec)
                or action.get('actionId') not in ids
                or action.get('batchId') != receipt['batch']):
            continue
        baseline = context['observations'][spec['chart']]
        by_key[key(spec), action['actionId']] = dict(
            spec=spec, started_at=start, baseline=baseline, observation=baseline,
            facts=set(), status='offered', sheet_action=action)
    if not by_key:
        return []
    result = []
    for found in exposures(conn, grant.player_id, receipt['id']):
        row = by_key.get((found['goal_key'], found['exposed']))
        if not row:
            continue
        original = json.loads(found['spec'])
        baseline = read_baseline(found['baseline'])
        if not can_follow(found, original, baseline, grant, now):
            continue
        # Continuous goals retain their original baselines in the ledger.
        # This sheet owns its delivery baseline and must prove new attendance.
        row['original'] = original
        if found['status'] in ('invalid', 'abandoned', 'replaced'):
            row['status'] = found['status']
        result.append(row)
    sheet_evidence.attach(conn, grant, result, now)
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
    if 'TAIKO_DA2_RUN_ID' in os.environ:
        from .ledger import Ledger
        snapshot = Ledger(path).snapshot()
    else:
        snapshot = (closing(sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True))
                    if path.is_file() else nullcontext(None))
    with snapshot as conn:
        ready = getattr(conn, 'postgres', False)
        if conn is not None and not ready:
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
        checkpoints = [row.get('score_checkpoint', row['observation']) for row in rows]
        advance_rows(grant, rows, now)
        for row, previous in zip(rows, checkpoints):
            # A known contradiction survives a gap in the retained score
            # history. Never use this check to complete the held sheet.
            current = row['observation']
            if ((row.get('missing_chain') or previous.get('scoreConflict'))
                    and evidence._same_player(previous, current)
                    and not evidence.score_consistent(previous, current, since=row['started_at'])):
                row['observation'] = dict(current, scoreConflict=True)
    with phase('makina.held_action_validity'):
        actions = [row['spec']['action'] for row in rows]
        actions.extend(row['original']['action'] for row in rows if row['original']['action'] != row['spec']['action'])
        statuses = candidates.action_statuses(grant, actions) if actions else {}
    validity = [candidates.invalid_reason(r['spec'], grant, statuses)
                or candidates.invalid_reason(r['original'], grant, statuses) for r in rows]
    result = {row['sheet_action']['actionId']: projection(row, full=full, publication=grant.publication_id,
                                                         validity=reason, grant=grant)
              for row, reason in zip(rows, validity)}
    result.update((action, progress) for action, (_, progress) in extra.items())
    grant.verify()
    return result
