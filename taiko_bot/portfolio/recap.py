"""What a player's new scores did to the sheet they last received. Pure and read-only.

A batch is frozen against one score Publication, so every goal on a fresh sheet
is still open. Completion is therefore read from the previous delivered batch:
its actions and baseline are compared with the current scores by the same
`settle` rules that write its outcome events, without recording anything.
"""
from .outcomes import observe, settle


def recap(batch, baseline, current, source_id, timestamp):
    """Rows for delivered actions that are now achieved or have measurably advanced.

    `batch` is the mapping `settle` takes (identity and `deliveredActions`). A
    specialist card asks for one play of the chart and has no score predicate,
    so a recorded attempt completes it.
    """
    actions = {action['actionId']: action for action in batch['deliveredActions']}
    after = observe(current, {action['chart_id'] for action in actions.values()})
    found = {}
    for event in settle(batch, baseline, after, source_id, timestamp):
        action, kind = actions[event['actionId']], event['eventType']
        if kind == 'GoalAchieved' or (kind == 'AttemptRecorded' and action['module'] == 'specialist'):
            found[event['actionId']] = dict(action=action, state='achieved', progress=None)
        elif kind == 'GoalProgressed':
            found.setdefault(event['actionId'], dict(action=action, state='progressed', progress=event['payload']))
    return [found[key] for key in actions if key in found]
