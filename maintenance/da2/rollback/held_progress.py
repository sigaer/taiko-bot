"""Suppress inferred achievements and progress in the old sheet during maintenance."""


def read(grant, growth_path, batch_id, ids, now):
    grant.verify()
    # The caller fills missing IDs from current_values, which can reveal
    # a different binding's progress on an old signed card.
    return {key: dict(state='unknown', current=None, score=None, met=None, gold=False) for key in ids}
