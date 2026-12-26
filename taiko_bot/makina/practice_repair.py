"""Reconcile a restored parent chain with facts already proved by its endpoints."""
import json

from . import evidence, goal_rewards
from .continuous_evidence import achievement, attendance, growth_facts
from .release_calendar import ANCHOR


def _same_stage(raw, current):
    # A second live binding can prove the same physical endpoint. Compare
    # only for deduplication, never to authorize or settle a different goal.
    prior = json.loads(raw).get('current_observation')
    return (prior and prior.get('rawChart') == current.get('rawChart')
            and all(prior.get(k) == current.get(k)
                    for k in ('source', 'authority', 'player', 'sourceAccount', 'chart', 'topology'))
            and prior['record']['stage_cnt'] == current['record']['stage_cnt'])


def recorded(conn, player, chart, current, play, *, endpoints, historical):
    if conn.execute("SELECT 1 FROM practice_event WHERE player=? AND chart=? AND publication=? AND kind='play'",
                    (player, chart, current['publication'])).fetchone():
        return current['publication']
    if historical:
        # The actual play can precede a metadata-only endpoint receipt.
        # A lower counter in between is a separate, recoverable practice.
        sql = "SELECT detail,publication FROM practice_event WHERE player=? AND chart=? AND kind='play' "
        if play['occurred_at'] is not None:
            rows = conn.execute(sql + 'AND occurred_at=?', (player, chart, play['occurred_at']))
        else:
            rows = conn.execute(sql + "AND occurred_at IS NULL AND interval_start<=? AND interval_end>=? "
                                "AND detail LIKE ?", (player, chart, play['interval_start'], play['interval_end'],
                                                      '%durable_source_endpoints%'))
        for raw, publication in rows:
            if _same_stage(raw, current):
                return publication
    if endpoints:
        row = conn.execute("SELECT detail FROM practice_event WHERE player=? AND chart=? AND kind='play' "
                           "ORDER BY id DESC LIMIT 1", (player, chart)).fetchone()
        if row:
            last = json.loads(row[0]).get('current_observation')
            if last and evidence._same_player(last, current):
                if last['record']['stage_cnt'] >= current['record']['stage_cnt']:
                    return last['publication']
    return None


def growth(conn, player, existing, repair, spec, previous, current, start, play):
    if existing and not repair:
        return
    prior = {}
    if repair:
        # The broad receipt may not have proved *any* score change after
        # issuance, or only an interval. Do not hide a newly provable PB,
        # but never append a second copy of the same clock or milestone.
        prior = {kind: (number, json.loads(raw)) for number, kind, raw in conn.execute(
            "SELECT id,kind,detail FROM practice_event WHERE player=? AND chart=? AND publication=? "
            "AND kind IN ('growth-pb','growth-flag','growth-crown') ORDER BY id",
            (player, current['chart'], existing or repair))}
    if existing:
        for kind, field in (('growth-pb', 'high_score'), ('growth-flag', 'best_score_rank')):
            if kind not in prior:
                continue
            number, old = prior[kind]
            lower, end = old['previous_observation'], old['current_observation']
            # The earlier value changed without a play. It was already
            # present when the full, previously missing play edge began.
            if (old.get('evidence') == 'durable_source_endpoints'
                    and evidence._same_player(lower, previous) and evidence._same_player(end, current)
                    and lower['sequence'] < previous['sequence'] < current['sequence'] <= end['sequence']
                    and lower['record']['stage_cnt'] == previous['record']['stage_cnt']
                    and end['record']['stage_cnt'] == current['record']['stage_cnt']
                    and previous['record'][field] == current['record'][field] == end['record'][field]):
                yield 'correction', dict(spec, category='correction', behavior_category='correction'), dict(
                    play, refines=number, corrected=kind, attribution='counter_correction',
                    reward_week=None, occurred_at=None, grade='B')
    for kind, actual, proof in growth_facts(spec, previous, current, start, play):
        if kind in prior:
            number, old = prior[kind]
            end = old['current_observation']
            field = {'growth-pb': 'high_score', 'growth-flag': 'best_score_rank'}.get(kind)
            same = (current['record'][field] == end['record'][field] if field
                    else proof['crowns'] == old.get('crowns'))
            if same:
                old_start = old['previous_observation']
                new_baseline = (field and previous['sequence'] > old_start['sequence']
                                and previous['record'][field] != old_start['record'][field])
                if not new_baseline and (old['occurred_at'] is not None or all(
                        old[k] == proof[k] for k in ('occurred_at', 'interval_start', 'interval_end'))):
                    continue
                if old.get('evidence') == 'durable_source_endpoints':
                    proof = dict(proof, refines=number)
        yield kind, actual, proof


def locate_passes(conn, grant, now, gap, goals, previous, samples, event):
    """A standing/interval can be narrowed only by replaying the original target.

    Append a located proof without replacing the old receipt. Never move an
    already assigned pass between weeks. Subsequent gold still needs its own
    verified transition after this pass.
    """
    issued = {t['id']: t for t in goals if t['status'] == 'completed' and goal_rewards.counts(t['spec'])}
    if not issued:
        return
    rows = conn.execute("""SELECT id,target_id,detail,reward_week FROM practice_event e
        WHERE player=? AND chart=? AND publication=? AND kind='goal' AND occurred_at IS NULL
        AND NOT EXISTS (SELECT 1 FROM practice_event p WHERE p.player=e.player AND p.target_id=e.target_id
                        AND p.kind='goal' AND p.id>e.id)""",
                        (grant.player_id, gap['chart'], gap['end_publication'])).fetchall()
    for original, number, raw, assigned in rows:
        target = issued.get(number)
        if not target or json.loads(raw).get('evidence') != 'durable_source_endpoints':
            continue
        baseline, spec, since = json.loads(target['baseline']), target['spec'], target['started_at']
        prior = previous
        for current in samples:
            if prior['sequence'] >= baseline['sequence']:
                play = attendance(prior, current, since, now)
                proof = achievement(spec, baseline, prior, current, since, play) if play else None
                if proof is not None:
                    week = proof['reward_week']
                    if week is not None and week >= ANCHOR and assigned in (None, week):
                        located = event(conn, grant, number, 'goal', spec, dict(proof, refines=original),
                                        now, prior, current, baseline)
                        if located:
                            already = conn.execute("SELECT 1 FROM practice_event WHERE player=? AND target_id=? "
                                                   "AND kind='gold' LIMIT 1", (grant.player_id, number)).fetchone()
                            target['gold'] = bool(already or (proof.get('gold_clock') is not False
                                                              and goal_rewards.gold(spec, prior, current)))
                    break
            prior = evidence.advance(prior, current)
