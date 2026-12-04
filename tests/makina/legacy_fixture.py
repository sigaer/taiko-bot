"""Frozen synthetic legacy rows for adoption tests; no retired weekly writer."""
from taiko_bot.makina import candidates, evidence
from taiko_bot.makina.economy import load_rules
from taiko_bot.makina.ledger import Ledger, observe_player, publication, encode, credit
from taiko_bot.makina.reward_weeks import week_start, WEEK


def seed_started_goal(world, status):
    with world.fx.reader.grant(world.fx.actor) as grant, Ledger(world.path).transaction() as conn:
        spec = next(s for s in candidates.list_candidates(grant) if s['category'] == 'score_growth')
        baseline = evidence.capture(spec, grant)
        observe_player(conn, grant, world.now)
        week = week_start(world.now)
        conn.execute('INSERT INTO cycle VALUES(?,?,?,?,?,?,?,?,NULL)',
                     (grant.player_id, week, week+WEEK, week+WEEK+86400, encode(publication(grant)),
                      encode(load_rules()), '{}', 10))
        conn.execute('INSERT INTO mission(player,week,spec,status,accepted_at,baseline,observation) VALUES(?,?,?,?,?,?,?)',
                     (grant.player_id, week, encode(spec), status, world.now, encode(baseline), encode(baseline)))
        return spec, baseline


def seed_paid_week(world, *, tiers):
    with world.fx.reader.grant(world.fx.actor) as grant:
        spec = next(s for s in candidates.list_candidates(grant) if s['category'] == 'replay')
        baseline = evidence.capture(spec, grant)
    started = world.now
    world.play()
    world.fx.offer(world.pool())
    rules, player, week = load_rules(), world.fx.player, week_start(started)
    with world.fx.reader.grant(world.fx.actor) as grant, Ledger(world.path).transaction() as conn:
        observe_player(conn, grant, started)
        conn.execute('INSERT INTO cycle VALUES(?,?,?,?,?,?,?,?,NULL)',
                     (player, week, week+WEEK, week+WEEK+86400, encode(publication(grant)), encode(rules), '{}', 10))
        current = evidence.capture(spec, grant)
        conn.execute("INSERT INTO mission(player,week,spec,status,accepted_at,completed_at,baseline,observation,grade) "
                     "VALUES(?,?,?,'completed',?,?,?,?,'A')", (player, week, encode(spec), started, world.now,
                     encode(baseline), encode(current)))
        mission = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute("INSERT INTO evidence_event(player,week,mission_id,publication,reference,grade,achieved,reason,"
                     "occurred_at,observed_at,rule_version) VALUES(?,?,?,?,?,'A',1,'synthetic legacy',?,?,?)",
                     (player, week, mission, grant.publication_id, 'legacy-proof', current['lastPlayAt'], world.now, rules['version']))
        proof = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        cycle = conn.execute('SELECT * FROM cycle').fetchone()
        credit(conn, player, cycle, rules, 'MissionCompleted', f'mission/{mission}', world.now, 'legacy', 'legacy-proof',
               raw=2, mission=mission, evidence=proof)
        for tier, award in enumerate(rules['tiers'][:tiers], 1):
            credit(conn, player, cycle, rules, 'WeeklyTier', f'tier/{tier}', world.now, 'legacy', 'legacy-proof',
                   tier=tier, exp=award['exp'], sand=award['sand'])
