"""The recommendation owner freezes only the cards it actually assigns to display."""
from .batch_selection import readiness
from .contracts import QUOTAS

_FIELDS = ("actionId", "family", "module", "kind", "goal", "title", "course", "stars", "target", "challenge")


def card(action):
    row = {key: action.get(key) for key in _FIELDS}
    lifecycle = action.get("lifecycle") or {}
    fit = ((action.get("evidence") or {}).get("details") or {}).get("fit") or {}
    row.update(chartId=action["chart_id"], lifecycle={k: lifecycle[k] for k in ("field", "threshold") if k in lifecycle},
               readiness=readiness(action), trainingStage=fit.get("stage"))
    return row


def valid_card(row):
    # Reject corrupt or expanded projections rather than forwarding private fields.
    if not isinstance(row, dict) or set(row) != {*_FIELDS, "chartId", "lifecycle", "readiness", "trainingStage"}:
        return False
    if row["module"] not in QUOTAS or not all(isinstance(row[k], str) and row[k] for k in
                                              ("chartId", "actionId", "family", "kind", "goal", "title")):
        return False
    if type(row["course"]) is not int or row["course"] not in range(1, 6):
        return False
    if type(row["stars"]) is not int or row["stars"] not in range(1, 11):
        return False
    if any(v is not None and type(v) is not int for v in (row["target"], row["challenge"])):
        return False
    if any(v is not None and not isinstance(v, str) for v in (row["trainingStage"], row["readiness"])):
        return False
    rule = row["lifecycle"]
    return (isinstance(rule, dict) and rule.keys() <= {"field", "threshold"}
            and isinstance(rule.get("field", ""), str)
            and (rule.get("threshold") is None or type(rule["threshold"]) is int))


def assigned_cards(db, batch_id, action_ids):
    """Project existing owner assignments, including batches issued before Makina enabled."""
    import json

    rows = db.execute("""SELECT action.value FROM batches b, json_each(b.material,'$.candidatePool') action
        WHERE b.id=? AND json_extract(action.value,'$.actionId') IN
        (SELECT value FROM json_each(?))""", (batch_id, json.dumps(action_ids)))
    projected = [card(json.loads(row[0])) for row in rows]
    by_id = {row['actionId']: row for row in projected}
    if (len(projected) != len(by_id) or set(by_id) != set(action_ids)
            or not all(valid_card(row) for row in projected)):
        return ()
    return tuple(by_id[key] for key in action_ids)


def record_displays(root, player, result, sequence):
    """Only filtered display fields may cross from the owner into Makina storage."""
    import logging
    from taiko_bot.makina.display_receipts import save_displays

    if type(sequence) is not int:
        return
    try:
        scope = dict(batchId=result['batchId'], publicationId=result['playerSnapshotId'],
                     sequence=sequence, fingerprint=result['playerFingerprint'], catalogRevision=result['catalogRevision'])
        cards = [card(action) for action in result['displayActions']]
        if all(valid_card(projected) for projected in cards):
            save_displays(root, player, scope, cards)
    except (OSError, KeyError, ValueError, TypeError) as error:
        logging.getLogger(__name__).warning('Makina display receipts unavailable (%s)', type(error).__name__)
