"""Immutable SQLite snapshot aggregates; all cells require ten distinct players."""
from collections import Counter, defaultdict
import json
from .common import NI, SUPPRESSED, count, distribution, partition, binary

TABLES = ('player','profile','cycle','mission','evidence_event','crown_milestone','reward','activity',
          'practice_preferences','plan_generation','mission_replacement_history','achievement_unlock',
          'purchase','inventory_entitlement','growth_memory','legacy_profile','legacy_milestone')


def audit(db, rules, now, config):
    tables = {name:[dict(r) for r in db.execute('SELECT * FROM '+name)] for name in TABLES}
    profiles = tables['player']
    members = {r['player'] for r in profiles}
    n = len(members)
    engaged = {r['player'] for r in tables['mission'] if r['accepted_at'] is not None}
    engaged |= {r['player'] for r in tables['evidence_event'] if r['achieved'] and r['grade'] in ('A','B')}
    engaged |= {r['player'] for r in tables['cycle'] if r['original_cap']>0}
    # No event, sum, timestamp, derived rate, zero cell or checksum from a small population.
    if n<10:
        withheld = dict(status=NI, disclosure=SUPPRESSED,
            population=count(n), engaged=count(len(engaged)),
            reason='fewer than ten distinct Makina players; all lifecycle, reward, purchase, achievement and timing cells withheld',
            completion_rate=NI, acceptance_rate=NI, preferences_effect=NI, exact_growth_times=NI)
        return {name:dict(withheld) for name in ('missions','economy','achievements','makina_activity')}, members, engaged
    # Retained for repeatable future snapshots, with distinct-player contributor gates.
    def groups(table, key):
        groups = defaultdict(list)
        for r in tables[table]:
            groups[key(r)].append(r)
        return {str(k): {'players':count(len({r['player'] for r in rows})),
                        'events':len(rows) if len({r['player'] for r in rows})>=10 else SUPPRESSED}
                for k,rows in groups.items()}
    missions = dict(population=n, engaged=count(len(engaged)),
        lifecycle=groups('mission',lambda r:(json.loads(r['spec'])['category'],r['status'])),
        evidence=groups('evidence_event',lambda r:(r['grade'],r['achieved'])),
        activity=groups('activity',lambda r:r['kind']),
        preferences=groups('practice_preferences',lambda r:(r['practice_focus'],r['challenge_intensity'])),
        cycles=groups('cycle',lambda r:'mature' if r['grace_end']<now.timestamp() else 'right_censored'),
        completion_rate=NI, acceptance_rate=NI,
        rate_limitation='must meet contributor threshold within mature accepted observable cycles; no pooled pseudoreplication')
    totals = {p:dict(exp=0,sand=0,bond=0,spent=0) for p in members}
    for r in tables['reward']:
        for k in ('exp','sand','bond'):
            totals[r['player']][k]+=r[k]
    for r in tables['purchase']:
        totals[r['player']]['spent']+=r['price']
    from taiko_bot.makina.views import level_progress
    for t in totals.values():
        t['available_sand']=t['sand']-t['spent']
        t.update({k:v for k,v in level_progress(t,rules).items() if k in ('level','bond_level')})
    economy = dict(population=n, totals={k:distribution(t[k] for t in totals.values()) for k in next(iter(totals.values()))},
                   purchases=groups('purchase',lambda r:r['item_id']), rewards=groups('reward',lambda r:(r['kind'],r['tier'])),
                   observed_growth_times=NI)
    achievements = dict(population=n, journey=groups('achievement_unlock',lambda r:(r['achievement_id'],r['legacy_verified'])),
                        legacy=groups('legacy_milestone',lambda r:r['milestone_id']),
                        baseline=groups('legacy_profile',lambda r:r['baseline_kind']),
                        inventory=groups('inventory_entitlement',lambda r:r['item_id']), true_wait_times=NI)
    return dict(missions=missions,economy=economy,achievements=achievements,
                makina_activity=dict(population=n,evidence=missions['evidence'],cycles=missions['cycles'],all_play_activity=NI)),members,engaged
