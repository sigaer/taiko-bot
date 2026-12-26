"""Freeze delivery inputs and enroll scoped evidence; only QQ acknowledgements create targets."""
from datetime import datetime
import json

from taiko_bot.portfolio.acceptance import digest
from taiko_bot.runtime.request_timing import count
from . import candidates, evidence
from .continuous_targets import synchronize


def prepare(grant, batch, action_ids):
    grant.verify()
    ids = set(action_ids)
    cards = [c for c in grant.actions() if c['batchId'] == batch and c['actionId'] in ids]
    if {c['actionId'] for c in cards} != ids:
        raise ValueError('推荐送达清单与当前授权不一致')
    observations = evidence.capture_many(grant, {c['chartId'] for c in cards})
    predicted = [card['actionId'] for card in cards if card.get('readiness') in ('ready_now', 'reasonable_stretch')]
    fact_version, deadlines = (grant._batch.practice_context(batch, predicted)
                               if getattr(grant, '_batch', None) else (None, {}))
    pool = candidates.list_candidates(grant, cards=cards, observations=observations, fact_version=fact_version)
    # Keep the immutable display card, original goal key and settlement predicate byte-for-byte compatible.
    # A repeated delivery does not extend the validity of an earlier prediction.
    for spec in pool:
        action = spec['action']['actionId']
        if action in deadlines:
            spec['predictionUntil'] = deadlines[action]
    if hasattr(grant, 'retain_practice'):
        grant.retain_practice(observations)
    grant.verify()
    return dict(version=1, player=grant.player_id, source=grant.source, binding=grant.binding_observation,
                batch=batch, actions=list(action_ids), publication=grant.publication_id, sequence=grant.sequence,
                pool=pool, observations=observations)


def pending_deliveries(conn, grant):
    if not getattr(grant, '_batch', None):
        return []
    after = conn.execute('SELECT COALESCE(MAX(delivery),0) FROM practice_delivery_sync WHERE player=?',
                         (grant.player_id,)).fetchone()[0]
    return grant._batch.growth_deliveries(after)


def recover(conn, grant, now, receipts=None):
    """The receipt and its source observations survive an interrupted post-send sync."""
    if getattr(grant, '_batch', None) is None:
        return set()
    added = set()
    receipts = pending_deliveries(conn, grant) if receipts is None else receipts
    count("unprocessed_receipts", len(receipts))
    if not receipts:
        return added
    grant.verify()
    for receipt in receipts:
        context = json.loads(receipt['growth'])
        ids = json.loads(receipt['actions'])
        if (context['version'] != 1 or context['player'] != grant.player_id
                or context['batch'] != receipt['batch'] or context['actions'] != ids
                or any(s['action']['actionId'] not in ids for s in context['pool'])):
            raise ValueError('送达回执不完整')
        reason = 'synchronized'
        if (context['binding'], context['source']) != (grant.binding_observation, grant.source):
            reason = 'identity contract changed'
        else:
            start = int(datetime.fromisoformat(receipt['at']).timestamp())
            if start > now:
                raise ValueError('送达时间晚于当前核验时间')
            statuses = candidates.action_statuses(grant, (s.get('action') for s in context['pool']))
            pool = [s for s in context['pool'] if candidates.invalid_reason(s, grant, statuses) is None]
            added.update(synchronize(conn, grant, pool, start, baselines=context['observations'], delivery=receipt['id']))
        conn.execute('INSERT INTO practice_delivery_sync VALUES(?,?,?,?,?)',
                     (grant.player_id, receipt['id'], digest(context), reason, now))
    grant.verify()
    return added
