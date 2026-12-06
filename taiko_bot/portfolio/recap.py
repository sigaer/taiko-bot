"""What a player's new scores did to the sheet they last received. Pure and read-only.

A batch is frozen against one score Publication, so every goal on a fresh sheet
is still open. Completion is therefore read from the previous delivered batch:
its actions and baseline are compared with the current scores by the same
`settle` rules that write its outcome events, without recording anything.
"""
from .outcomes import observe, settle
from . import policy


def recap(batch, baseline, current, source_id, timestamp):
    """Rows for delivered actions that are now achieved or have measurably advanced.

    `batch` is the mapping `settle` takes (identity and `deliveredActions`). A
    specialist card asks for one play of the chart and has no score predicate,
    so a recorded play completes it, unless that play is known to precede the
    card's delivery. A source that cannot date its plays keeps the benefit of
    the doubt, as it does for every score goal.
    """
    actions = {action['actionId']: action for action in batch['deliveredActions']}
    after = observe(current, {action['chart_id'] for action in actions.values()},
                    r3=batch.get('policyVersion') == policy.R3)
    found = {}
    for event in settle(batch, baseline, after, source_id, timestamp):
        action, kind = actions[event['actionId']], event['eventType']
        played = (kind == 'AttemptRecorded' and action['module'] == 'specialist'
                  and (event['payload'].get('attempted') is True if batch.get('policyVersion') == policy.R3
                       else event['payload'].get('attempted') is not False))
        if kind == 'GoalAchieved' or played:
            found[event['actionId']] = dict(action=action, state='achieved', progress=None)
        elif kind == 'GoalProgressed':
            found.setdefault(event['actionId'], dict(action=action, state='progressed', progress=event['payload']))
    return [found[key] for key in actions if key in found]
