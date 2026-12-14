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


def transfer_publication(operation):
    """An unknown result can be retried only against this transactional Inbox.

    The original commit bytes, aggregate and sequence must all match. The
    durable Portfolio task is created inside the consumer transaction.
    """
    from uuid import NAMESPACE_URL, uuid5
    from .runtime import run_id, session

    run = run_id()
    with session("score") as cur:
        cur.execute("""SELECT aggregate_id,sequence,digest,effect_ref,status
            FROM score.outbox WHERE operation_id=%s AND kind='score.published' AND version=1 FOR UPDATE""",
                    (operation,))
        row = cur.fetchone()
        if not row or not row[0].startswith(f"score/{run}/"):
            raise ValueError("unrecognized score event")
        aggregate, sequence, expected, cid, status = row
        if str(uuid5(NAMESPACE_URL,aggregate+"/"+cid)) != str(operation):
            raise ValueError("unexpected score operation")
        cur.execute("""SELECT score.read_object(run_id,partition_key,source_id,manifest_digest)
            FROM score.commit_record WHERE run_id=%s AND source_id=%s AND commit_id=%s""",
                    (run, aggregate.split("/",2)[-1], cid))
        payload = bytes(cur.fetchone()[0])
        if sha256(payload).hexdigest()!=expected:
            raise ValueError("corrupt event")
        if status=="pending" and not claim(cur,"score",operation):
            raise RuntimeError("event already claimed")
    with session("portfolio") as cur:
        fresh=accept(cur,"portfolio","score",operation,aggregate,sequence,payload)
        if fresh:
            if status=="delivered" or not enqueue(cur,"portfolio",operation,aggregate,sequence,
                                               "portfolio.observe",1,cid,payload):
                raise ValueError("unpaired transfer")
        else:
            cur.execute("""SELECT aggregate_id,sequence,kind,version,effect_ref,digest FROM portfolio.outbox
                WHERE operation_id=%s""",(operation,))
            if cur.fetchone() != (aggregate,sequence,"portfolio.observe",1,cid,expected):
                raise ValueError("consumer effect missing")
    return fresh


def acknowledge_publication(operation):
    """Only confirm a committed, matching Inbox receipt, never a timeout."""
    from .runtime import run_id, session

    with session("portfolio",readonly=True) as cur:
        cur.execute("""SELECT aggregate_id,sequence,digest FROM portfolio.inbox
                    WHERE producer='score' AND operation_id=%s""",(operation,))
        proof=cur.fetchone()
        if not proof or not proof[0].startswith(f"score/{run_id()}/"):
            raise ValueError("missing consumer receipt")
    with session("score") as cur:
        cur.execute("""UPDATE score.outbox SET status='delivered'
              WHERE operation_id=%s AND aggregate_id=%s AND sequence=%s AND digest=%s
              AND kind='score.published' AND version=1 AND status IN ('unknown','delivered')""",
              (operation,*proof))
        if cur.rowcount!=1:
            raise ValueError("producer mismatch")
