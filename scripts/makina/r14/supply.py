"""Existing displayed actions and pure composition; never create a batch or receipt."""
from collections import Counter
import json
from .common import count, partition, distribution, binary, NI, week_start

CATEGORIES = ('replay','discovery','score_growth','specialist','crown','commission')


def catalog(songs):
    from taiko_bot.portfolio.inputs import read, revision, shelf
    from taiko_bot.portfolio.bot import PUBLIC_FILES
    from taiko_bot.portfolio.cn_shelf import offered_stars
    from hashlib import sha256
    merged, raw = (read(songs/n) for n in PUBLIC_FILES[:2])
    offered = offered_stars(merged, raw)
    # Public catalog counts do not contain players and do not need k suppression.
    official = {}
    chart_states = Counter()
    for row in raw:
        for course in range(1,6):
            value = str(row.get(f'level_{course}', '')).strip()
            if value.isascii() and value.isdecimal() and 1 <= int(value) <= 10:
                chart_states[str(row.get('shelf_status'))] += 1
        if str(row.get('shelf_status')) != '0':
            continue
        for course in range(1,6):
            value = str(row.get(f'level_{course}', '')).strip()
            if value.isascii() and value.isdecimal() and 1 <= int(value) <= 10:
                official[f"song:{row['id']}:course:{course}"] = int(value)
    return dict(revision=revision(songs), files={n:sha256((songs/n).read_bytes()).hexdigest() for n in PUBLIC_FILES},
                authority='Wahlap Song API local production snapshot; runtime additionally intersects merged shelf',
                cn_songs=len({c.split(':')[1] for c in official}), cn_charts=len(official),
                runtime_eligible_charts=len(offered), official_runtime_difference=len(set(official)^set(offered)),
                by_course=dict(Counter(c.rsplit(':',1)[1] for c in official)),
                by_stars=dict(Counter(official.values())),
                chart_shelf_states=dict(chart_states),
                song_shelf_states=dict(Counter(str(r.get('shelf_status')) for r in raw))), {int(r['id']) for r in merged}


def batch_metadata(grant):
    batch = grant._batch
    if batch is None or not batch.exists():
        return {'state':'no_batch','displayed':0}
    with batch._transaction(read=True) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='batches'").fetchone():
            return {'state':'no_table','displayed':0}
        row = db.execute("""SELECT id,snapshot,sequence,fingerprint,
            json_extract(material,'$.catalogRevision') revision,
            json_extract(state,'$.displayIds') ids,
            json_extract(state,'$.invalidated') invalidated
            FROM batches ORDER BY rowid DESC LIMIT 1""").fetchone()
        if not row:
            return {'state':'no_batch','displayed':0}
        ids = json.loads(row['ids'] or '[]')
        state = 'current' if tuple(row[k] for k in ('snapshot','sequence','fingerprint')) == (
            grant.publication_id,grant.sequence,grant.fingerprint) else 'stale_publication'
        return {'state':state,'displayed':len(ids),
                'revoked':len(set(ids)&set(json.loads(row['invalidated'] or '[]')))}


def inspect(grant, db, rules, now):
    from taiko_bot.makina.candidates import list_candidates, _display_contract
    from taiko_bot.makina.adaptive import compose, level, goal_key
    from taiko_bot.makina.plan_state import settings, history, exchanges
    from taiko_bot.makina.ledger import crown_state
    from taiko_bot.makina.planning import missions, task
    from taiko_bot.makina.economy import evaluate_week
    meta = batch_metadata(grant)
    cards = grant.actions()
    contracts = [c for c in cards if _display_contract(c, grant)]
    pool = list_candidates(grant)
    focus, intensity = settings(db, grant.player_id)
    week = week_start(now)
    hist = history(db, grant.player_id, week)
    effective = '挑战' if hist['boost'] and intensity == '均衡' else intensity
    crowns = crown_state(db, grant.player_id)
    rows = missions(db, grant.player_id, week)
    manual = exchanges(db, grant.player_id, week)
    rejected = {goal_key(r['spec']) for r in rows if r['id'] in {m[0] for m in manual}}
    pinned = {m[1] for m in manual}
    allowed = [s for s in pool if goal_key(s) not in rejected]
    reserved = [r['spec'] for r in rows if r['status'] in ('accepted','completed','abandoned') or
                (r['status']=='offered' and r['id'] in pinned and r['spec'] in allowed)]
    challenges = {goal_key(r['spec']) for r in rows if level(r['spec'])=='stretch'}
    selected, desired = compose(rules, allowed, crowns, reserved, focus, effective, hist['recent'], challenges)
    # Separate fresh composition for the supply-only counterfactual; no reserved achievements replayed.
    fresh, _ = compose(rules, pool, crowns, [], focus, effective, hist['recent'])
    variants = {}
    for label, f, i in [('current',focus,effective),('composition_only','均衡','轻松'),
                       ('focus_exploration','探索',effective),('focus_score','成绩',effective),
                       ('focus_specialist','专项',effective),('focus_crown','皇冠',effective),
                       ('intensity_challenge',focus,'挑战')]:
        choices,_ = compose(rules,pool,crowns,[],f,i,hist['recent'])
        variants[label] = choices
    categories = {c: len([s for s in pool if s['category']==c]) for c in CATEGORIES}
    unique = {c:len({s['chart'] for s in pool if s['category']==c}) for c in CATEGORIES}
    fresh_tasks = [task(s) for s in fresh]
    maximum = evaluate_week(rules,fresh_tasks,fresh_tasks,crowns.copy())
    return dict(meta=meta, actions=len(cards), valid_contracts=len(contracts), categories=categories,
                unique=unique, action_charts={c['chartId'] for c in cards},
                action_songs={c['chartId'].split(':')[1] for c in cards},
                pool=pool, selected=selected, fresh=fresh, variants=variants, crowns=crowns,
                plan_categories=Counter(s['category'] for s in selected),
                plan_intensity=Counter(level(s) for s in selected),
                actual_plan=sum(r['status'] not in ('invalid','replaced') for r in rows),
                maximum=maximum, focus=focus, intensity=intensity)


def aggregate(rows):
    n = len(rows)
    result = dict(population=n, batch_states=partition(Counter(r['meta']['state'] for r in rows)),
                  valid_actions=distribution(r['actions'] for r in rows),
                  accounts_with_actions=binary(sum(r['actions']>0 for r in rows),n),
                  contract_rejections=NI, revoked_or_removed_actions=NI,
                  explanation='grant.actions filters stale, revoked, absent receipts and off-shelf cards; missing reasons cannot all be separated',
                  categories={}, projection={})
    for c in CATEGORIES:
        result['categories'][c] = dict(accounts_with_candidate=binary(sum(r['categories'][c]>0 for r in rows),n),
            candidates_all=distribution(r['categories'][c] for r in rows),
            candidates_positive=distribution(r['categories'][c] for r in rows if r['categories'][c]),
            charts_positive=distribution(r['unique'][c] for r in rows if r['unique'][c]),
            duplicate_alternatives=distribution(r['categories'][c]-r['unique'][c] for r in rows if r['categories'][c]),
            no_actions_accounts=binary(sum(r['actions']==0 for r in rows),n),
            already_met_vs_evidence_vs_removed=NI)
    result['projection'] = dict(selected_slots=distribution(len(r['selected']) for r in rows),
        existing_slots=distribution(r['actual_plan'] for r in rows),
        fresh_slots=distribution(len(r['fresh']) for r in rows),
        full_completion_quality=partition(Counter(r['maximum']['cycle_quality'] for r in rows)),
        caveat='pure compose with existing preferences/history/crowns/reserved slots; not refresh and not issued missions')
    contributors = sum(r['actions']>0 for r in rows)
    if contributors>=10:
        result['distinct_displayed_charts'] = len(set().union(*(r['action_charts'] for r in rows)))
        result['distinct_displayed_songs'] = len(set().union(*(r['action_songs'] for r in rows)))
    else:
        result['distinct_displayed_charts'] = result['distinct_displayed_songs'] = count(contributors)
    return result
