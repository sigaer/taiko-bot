"""Prepare in memory; create targets only by consuming durable QQ acknowledgements."""
from datetime import datetime
import json

from taiko_bot.portfolio.acceptance import digest
from . import candidates, evidence
from .continuous_targets import synchronize


def prepare(grant, batch, action_ids):
    grant.verify()
    ids = set(action_ids)
    cards = [c for c in grant.actions() if c['batchId'] == batch and c['actionId'] in ids]
    if {c['actionId'] for c in cards} != ids:
        raise ValueError('推荐送达清单与当前授权不一致')
    observations = evidence.capture_many(grant, {c['chartId'] for c in cards})
    pool = candidates.list_candidates(grant, cards=cards, observations=observations)
    grant.verify()
    return dict(version=1, player=grant.player_id, source=grant.source, binding=grant.binding_observation,
                batch=batch, actions=list(action_ids), publication=grant.publication_id, sequence=grant.sequence,
                pool=pool, observations=observations)


def recover(conn, grant, now):
    """The receipt and its source observations survive an interrupted post-send sync."""
    if getattr(grant, '_batch', None) is None:
        return set()
    before = {r[0] for r in conn.execute('SELECT id FROM practice_target WHERE player=?', (grant.player_id,))}
    grant.verify()
    for receipt in grant._batch.growth_deliveries():
        if conn.execute('SELECT 1 FROM practice_delivery_sync WHERE player=? AND delivery=?',
                        (grant.player_id, receipt['id'])).fetchone():
            continue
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
            pool = [s for s in context['pool'] if candidates.invalid_reason(s, grant) is None]
            synchronize(conn, grant, pool, start, baselines=context['observations'], delivery=receipt['id'])
        conn.execute('INSERT INTO practice_delivery_sync VALUES(?,?,?,?,?)',
                     (grant.player_id, receipt['id'], digest(context), reason, now))
    grant.verify()
    return {r[0] for r in conn.execute('SELECT id FROM practice_target WHERE player=?', (grant.player_id,))} - before
