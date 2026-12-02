"""Deterministic population-weighted bounds, not invented player probabilities.

Invoked inside the scan, while anonymous feature rows and displayed specs remain
in memory. No row-level artifact is serialized. One-shot opportunities are retired
on completion; a renewable ceiling is separately and explicitly conditional.
"""
from collections import Counter
from copy import deepcopy
from math import ceil

from r14.common import distribution, partition, count, binary, NI, SUPPRESSED

HORIZONS = (12,26,52)


def rules_for(base, name):
    r = deepcopy(base)
    if name == 'category_budget':
        # One minimal integer budget step; not an empirically recommended uplift.
        r['categories']['replay']['cap'] += r['categories']['replay']['rewards']['play']
    elif name == 'tier_thresholds':
        for t in r['tiers'][:-1]:
            t['growth'] -= 1
    elif name == 'exp_bond_curve':
        r['exp_base'] -= 1
        r['bond_thresholds'] = [max(0,x-1) for x in r['bond_thresholds']]
    elif name == 'sand_income':
        for t in r['tiers']:
            t['sand'] += 1
    return r


def aggregate_path(paths, horizon):
    n = len(paths)
    if n<10:
        return {'status':SUPPRESSED,'n':count(n)}
    result = {'n':n}
    for key in ('exp','sand','bond','level','bond_level','balance','spent','owned','paid_tiers','growth','slots'):
        result[key] = distribution(p[horizon][key] for p in paths)
    result['highest_tier_at_horizon'] = partition(Counter(p[horizon]['paid_tiers'] for p in paths))
    return result


def timing_summary(paths, targets):
    """Right-censor missing milestones; never compute quantiles only among achievers."""
    out = {}
    for key in targets:
        times = [p['timing'].get(key) for p in paths]
        reached = sum(t is not None for t in times)
        out[key] = {'reached_by_52': binary(reached,len(times))}
        if 0 < reached < 10 or 0 < len(times)-reached < 10 or len(times)<10:
            out[key]['week_distribution'] = SUPPRESSED
        else:
            # 53 is a censoring marker, never an invented event time.
            ordered = sorted(t if t is not None else 53 for t in times)
            out[key]['week_distribution'] = {
                f'P{p}': ('>52 / right censored' if ordered[ceil(len(ordered)*p/100)-1]==53
                           else ordered[ceil(len(ordered)*p/100)-1])
                for p in (10,50,90)} if ordered else NI
    return out


def model(config, rows):
    from taiko_bot.makina.economy import evaluate_week
    from taiko_bot.makina.planning import task
    from taiko_bot.makina.views import level_progress
    from taiko_bot.makina.adaptive import compose
    base = config['rules']
    shop = config['shop']
    result = dict(schema='makina-r14-deterministic-bounds-v1', population=len(rows),
        interpretation='equal weight per verified unique native account; no synthesized members or acceptance probabilities',
        accepted_completion_rate=NI, calibrated_forecast=NI,
        definitions={
            'no_future_validated_events':'zero new Journey rewards; not a claim that unobserved players are inactive',
            'visible_dates_one_shot':'repeat the 84-day visible active-week count as a conditional cadence; complete offered goals once then retire all non-replay/non-specialist behavior goals; not an estimated success rate',
            'every_week_one_shot':'all 52 weeks available, all issued valid goals completed, nonrepeatable goals retired; same chart IDs retained',
            'renewable_ceiling':'conditional new legal equivalent targets supplied each week; not current supply or a forecast; frozen source offers cannot really repeat discovery/crown/PB indefinitely'},
        cases={}, sensitivity={}, analytical={})
    variants = ('current','composition_only','category_budget','tier_thresholds','exp_bond_curve','sand_income','shop_prices')
    scenarios = ('no_future_validated_events','visible_dates_one_shot','every_week_one_shot','renewable_ceiling')
    for variant in variants:
        rules = rules_for(base,variant)
        prices = [dict(i, price=max(1,i['price']-1)) if variant=='shop_prices' else i for i in shop]
        cases = {}
        for scenario in scenarios:
            paths = []
            targets = [f'level_{x}' for x in (5,10,20,30)]+[f'bond_{x}' for x in (2,5,10)]
            targets += [f'{prefix}_{item["id"]}' for item in prices for prefix in ('affordable','purchased')]
            for row in rows:
                sup = row['supply']
                chosen = sup['variants']['composition_only' if variant=='composition_only' else 'current']
                if variant=='category_budget':
                    chosen,_ = compose(rules,sup['pool'],sup['crowns'],[],sup['focus'],sup['intensity'],[])
                tasks = [task(s) for s in chosen]
                crowns = sup['crowns'].copy()
                remaining = tasks[:]
                totals = dict(exp=0,sand=0,bond=0)
                owned, spent, path = set(),0,{'timing':{}}
                visible_weeks = min(12,row['activity']['windows'][84]['weeks'])
                # Deterministic count schedule avoids treating visible weeks as a probability.
                for week in range(1,53):
                    active = scenario!='no_future_validated_events' and (
                        scenario!='visible_dates_one_shot' or week*visible_weeks//12 > (week-1)*visible_weeks//12)
                    issued = tasks if scenario=='renewable_ceiling' else remaining
                    done = issued if active else []
                    seen = sup['crowns'].copy() if scenario=='renewable_ceiling' else crowns
                    value = evaluate_week(rules,issued,done,seen)
                    for key in totals:
                        totals[key]+=value[key]
                    levels = level_progress(totals,rules)
                    for target in (5,10,20,30):
                        if levels['level']>=target:
                            path['timing'].setdefault(f'level_{target}',week)
                    for target in (2,5,10):
                        if levels['bond_level']>=target:
                            path['timing'].setdefault(f'bond_{target}',week)
                    if active and scenario!='renewable_ceiling':
                        remaining = [t for t in remaining if (t.behavior_category or t.category) in ('replay','specialist')]
                    for item in sorted(prices,key=lambda i:(i['price'],i['id'])):
                        if totals['sand']>=item['price']:
                            path['timing'].setdefault('affordable_'+item['id'],week)
                        if item['id'] not in owned and totals['sand']-spent>=item['price']:
                            owned.add(item['id']); spent+=item['price']
                            path['timing'].setdefault('purchased_'+item['id'],week)
                    if week in HORIZONS:
                        levels = level_progress(totals,rules)
                        path[week] = dict(totals,level=levels['level'],bond_level=levels['bond_level'],
                            balance=totals['sand']-spent,spent=spent,owned=len(owned),
                            paid_tiers=value['paid_tiers'],growth=value['normalized_growth'],slots=len(issued))
                paths.append(path)
            cases[scenario] = {str(h):aggregate_path(paths,h) for h in HORIZONS}
            cases[scenario]['timing'] = timing_summary(paths,targets)
            # Non-mutually-exclusive labels are deliberately not called beginner/active/veteran.
            bins = Counter(r['size'] for r in rows)
            cases[scenario]['collection_strata'] = (
                SUPPRESSED if any(v<10 for v in bins.values()) else {
                    size:{str(h):aggregate_path([p for p,r in zip(paths,rows) if r['size']==size],h)
                          for h in HORIZONS} for size in sorted(bins)})
        result['cases'][variant] = cases
    # No arbitrary percent perturbations: observed profiles, integer minimal steps and legal endpoint bounds.
    result['sensitivity'] = {
        'active_weeks':'0; observed visible-week lower bound; all weeks (cases above)',
        'acceptance_and_valid_completion':'[0,1] endpoints only; joint unidentifiable, no fitted midpoint',
        'candidate_supply':'existing displayed set; exhaustion of one-shot goals; conditional renewed equivalent supply',
        'discovery_absent':'drop discovery from existing pure composition',
        'crown_absent':'drop crown behavior including commissions from existing pure composition',
        'B_grade_share':'0 or 1 with all events valid: valuation unchanged; valid B evidence rate NOT IDENTIFIABLE',
        'system_invalid':'all current goals invalidated vs none; endpoints computed below',
        'return_interval':'2,4,12 weeks as deterministic schedule bounds, not observed player probabilities',
        'preferences':'all production focus and intensity choices on the same observed pool',
        'purchase_choice':'save all vs cheapest-first vs single target; attractiveness NOT IDENTIFIABLE',
        'parameter_steps':'minimal integer -1 growth threshold/EXP base/Bond threshold/shop price; +1 sand per tier; replay cap +one replay; not a proposed numeric release',
    }
    sensitivity_rows = {}
    for label in ('no_discovery','no_crown','no_discovery_or_crown','all_invalid','focus_exploration','focus_score','focus_specialist','focus_crown','intensity_challenge'):
        vals=[]
        for row in rows:
            s=row['supply']
            choices=s['variants'].get(label,s['fresh'])
            if label.startswith('no_'):
                choices=[x for x in choices if not (
                    ('discovery' in label and (x.get('behavior_category') or x['category'])=='discovery') or
                    ('crown' in label and (x.get('behavior_category') or x['category'])=='crown'))]
            tasks=[task(x) for x in choices]
            vals.append(evaluate_week(base,tasks,tasks,s['crowns'].copy(),invalidated=tasks if label=='all_invalid' else []))
        sensitivity_rows[label]={k:distribution(v[k] for v in vals) for k in ('exp','sand','bond','paid_tiers','normalized_growth')}
    result['sensitivity_results']=sensitivity_rows
    full_exp=sum(t['exp'] for t in base['tiers']); full_sand=sum(t['sand'] for t in base['tiers'])
    result['analytical']['max_weekly'] = dict(exp=full_exp,sand=full_sand,bond=max(base['bond_by_behavior_count']))
    result['analytical']['tiers'] = [dict(tier=i,growth=base['tiers'][i-1]['growth'],
         exp=sum(t['exp'] for t in base['tiers'][:i]),sand=sum(t['sand'] for t in base['tiers'][:i])) for i in range(1,6)]
    result['analytical']['level_exp'] = {str(level):sum(base['exp_base']+i*base['exp_step'] for i in range(level-1)) for level in (2,3,5,10,20,30)}
    result['analytical']['level_min_full_weeks'] = {k:ceil(v/full_exp) for k,v in result['analytical']['level_exp'].items()}
    result['analytical']['bond_min_full_weeks'] = {str(level):ceil(base['bond_thresholds'][level-1]/max(base['bond_by_behavior_count'])) for level in (2,5,10)}
    result['analytical']['shop_affordability_by_tier'] = {i['id']:{str(t):ceil(i['price']/sum(v['sand'] for v in base['tiers'][:t])) for t in range(1,6)} for i in shop}
    result['analytical']['whole_shop_by_tier'] = {str(t):ceil(sum(i['price'] for i in shop)/sum(v['sand'] for v in base['tiers'][:t])) for t in range(1,6)}
    result['analytical']['52_week_max_after_whole_shop'] = 52*full_sand-sum(i['price'] for i in shop)
    result['analytical']['return_cadence_max_income'] = {str(interval):{str(h):dict(exp=(h//interval)*full_exp,sand=(h//interval)*full_sand) for h in HORIZONS} for interval in (2,4,12)}
    result['population_strata'] = partition(Counter(r['size'] for r in rows))
    result['player_label_limits'] = {'newcomer':NI,'casual':NI,'regular':NI,'active':NI,'veteran':NI,'returning':NI,
        'reason':'collection lower bounds and visible dates cannot identify tenure or full activity; use explicit multi-axis bins, not invented archetypes'}
    return result
