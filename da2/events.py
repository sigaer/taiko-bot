"""Participant-local idempotency. A stored unknown outcome cannot be dispatched again."""

from hashlib import sha256
from .db import check_domain


def enqueue(cur, domain, operation, aggregate, sequence, kind, version, ref, payload):
    check_domain(domain)
    digest = sha256(payload).hexdigest()
    values = (aggregate, sequence, kind, version, digest, ref)
    cur.execute(
        f"""INSERT INTO {domain}.outbox(operation_id,aggregate_id,sequence,kind,version,digest,effect_ref)
          VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(operation_id) DO NOTHING""",
        (operation, *values),
    )
    if cur.rowcount:
        return True
    cur.execute(
        f"""SELECT aggregate_id,sequence,kind,version,digest,effect_ref FROM {domain}.outbox
                  WHERE operation_id=%s""",
        (operation,),
    )
    if cur.fetchone() != values:
        raise ValueError("operation conflict")
    return False


def claim(cur, domain, operation):
    check_domain(domain)
    cur.execute(
        f"""UPDATE {domain}.outbox SET status='unknown'
                 WHERE operation_id=%s AND status='pending' RETURNING effect_ref""",
        (operation,),
    )
    return cur.fetchone()


def accept(cur, domain, producer, operation, aggregate, sequence, payload):
    """Called inside the transaction that applies the consumer's mutation."""
    check_domain(domain)
    cur.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (domain + "/" + producer + "/" + aggregate,)
    )
    cur.execute(
        f"""SELECT aggregate_id,sequence,digest FROM {domain}.inbox
                  WHERE producer=%s AND operation_id=%s""",
        (producer, operation),
    )
    prior = cur.fetchone()
    values = (aggregate, sequence, sha256(payload).hexdigest())
    if prior:
        if prior != values:
            raise ValueError("event conflict")
        return False
    cur.execute(
        f"""SELECT coalesce(max(sequence),0)+1 FROM {domain}.inbox
                 WHERE producer=%s AND aggregate_id=%s""",
        (producer, aggregate),
    )
    if sequence != cur.fetchone()[0]:
        raise ValueError("sequence gap")
    cur.execute(f"INSERT INTO {domain}.inbox VALUES(%s,%s,%s,%s,%s)", (producer, operation, *values))
    return True
