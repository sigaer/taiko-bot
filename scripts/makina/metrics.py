"""Aggregate synthetic paths. Counters stay separate for each modeled player."""
from __future__ import annotations

from collections import defaultdict
from math import ceil

from .cohorts import simulate_player


def percentile(values, percent):
    """Empirical nearest rank. None denotes a right-censored first-hit time."""
    ordered = sorted(value for value in values if value is not None)
    rank = ceil(len(values) * percent / 100)
    return ordered[rank - 1] if 0 < rank <= len(ordered) else None


def distribution(rows, field):
    values = [row[field] for row in rows]
    return {f'{field}_p50': percentile(values, 50), f'{field}_p90': percentile(values, 90),
            f'{field}_max': max(values)}


def ratio(numerator, denominator):
    return round(numerator / denominator, 6) if denominator else None


def summarize_weeks(rows, tiers):
    result = {'member_weeks': len(rows), 'offline': sum(row['offline'] for row in rows)}
    for quality in ('full', 'limited', 'insufficient'):
        result[quality] = sum(row['cycle_quality'] == quality for row in rows)
    for field in ('raw_cap', 'raw_earned', 'normalized_growth', 'exp', 'sand', 'bond'):
        result.update(distribution(rows, field))
    for count, tier in enumerate(tiers, start=1):
        hits = sum(row['paid_tiers'] >= count for row in rows)
        result[f"tier_{tier['growth']}_n"] = hits
        result[f"tier_{tier['growth']}_rate"] = ratio(hits, len(rows))
    return result


def summarize_tasks(profile, rows):
    online = [row for row in rows if not row['offline']]
    for category in rows[0]['issued']:
        result = {'profile': profile, 'category': category, 'online_weeks': len(online),
                  'unavailable_weeks': sum(category not in row['active_categories'] for row in online)}
        for field in ('issued', 'invalid', 'repeated', 'completed'):
            result[field] = sum(row[field].get(category, 0) for row in online)
        result['unavailable_rate'] = ratio(result['unavailable_weeks'], len(online))
        for field in ('invalid', 'repeated', 'completed'):
            result[f'{field}_rate'] = ratio(result[field], result['issued'])
        yield result


def behavior_counts(rows):
    online = [row for row in rows if not row['offline']]
    scarce = [row for row in online if not {'discovery', 'crown'}.intersection(row['active_categories'])]
    return dict(online=len(online),
                earned_t1_t3=sum(1 <= row['paid_tiers'] <= 3 for row in online),
                earned_t2_t4=sum(2 <= row['paid_tiers'] <= 4 for row in online),
                earned_t4_plus=sum(row['paid_tiers'] >= 4 for row in online),
                earned_t5=sum(row['paid_tiers'] == 5 for row in online),
                online_growth_p50=percentile([row['normalized_growth'] for row in online], 50),
                online_tier_p50=percentile([row['paid_tiers'] for row in online], 50),
                scarce_weeks=len(scarce),
                scarce_tier_p50=percentile([row['paid_tiers'] for row in scarce], 50),
                scarce_growth_p50=percentile([row['normalized_growth'] for row in scarce], 50),
                unearned_perfect=sum(row['paid_tiers'] == 5 and
                                     (row['cycle_quality'] != 'full' or row['raw_earned'] != row['raw_cap'])
                                     for row in online))


def thresholds(rules):
    level_targets = {2, 3, 5, 10, 15, 20, 25, 30}
    total = 0
    targets = {}
    for level in range(2, rules['level_cap'] + 1):
        total += rules['exp_base'] + (level - 2) * rules['exp_step']
        if level in level_targets:
            targets['level', str(level)] = total
    for level in (2, 5, 10):
        targets['bond', str(level)] = rules['bond_thresholds'][level - 1]
    return targets


def player_economy(rows, rules, horizons, milestones):
    """Track a no-spend path and a parallel once-per-item shopping basket."""
    exp = bond = gross = balance = owned = 0
    first = {}
    checkpoint = {}
    guard = defaultdict(int)
    shop = sorted(rules['shop'], key=lambda item: (item['price'], item['id']))
    previously_offline = False
    for row in rows:
        week = row['week']
        previous = (exp, bond, gross, balance, owned)
        exp += row['exp']
        bond += row['bond']
        gross += row['sand']
        balance += row['sand']
        if not row['offline']:
            while owned < len(shop) and balance >= shop[owned]['price']:
                item = shop[owned]
                balance -= item['price']
                first['purchased', item['id']] = week
                owned += 1
        for item in shop:
            if gross >= item['price']:
                first.setdefault(('affordable', item['id']), week)
        for key, threshold in milestones.items():
            value = exp if key[0] == 'level' else bond
            if value >= threshold:
                first.setdefault(key, week)
        current = (exp, bond, gross, balance, owned)
        if row['offline']:
            guard['offline_weeks'] += 1
            guard['offline_changed'] += previous != current
            guard['offline_losses'] += any(new < old for new, old in zip(current, previous))
        elif previously_offline:
            guard['return_weeks'] += 1
            guard['return_with_growth'] += row['raw_earned'] > 0
        previously_offline = row['offline']
        guard['negative_income_weeks'] += min(row['exp'], row['bond'], row['sand']) < 0
        guard['abuse_attempts'] += row['abuse_attempts']
        guard['abuse_gain_sum'] += row['abuse_gain']
        if week in horizons:
            checkpoint[week] = dict(exp_total=exp, bond_total=bond, saved_sand=gross,
                                    after_shop=balance, owned=owned, all_bought=owned == len(shop))
    return first, checkpoint, guard


def collect(rules, scenarios):
    """Retain a single cohort of paths at a time; export only aggregates."""
    tables = {'weekly': [], 'economy': [], 'timing': [], 'tasks': []}
    summaries = {}
    horizons = scenarios['horizons']
    milestones = thresholds(rules)
    targets = dict(milestones)
    for item in rules['shop']:
        for metric in ('affordable', 'purchased'):
            targets[metric, item['id']] = item['price']

    for profile in scenarios['profiles']:
        weeks = defaultdict(list)
        snapshots = defaultdict(list)
        times = defaultdict(list)
        checks = defaultdict(int)
        for member in range(scenarios['members']):
            path = list(simulate_player(rules, scenarios, profile, member))
            if [r['week'] for r in path] != list(range(1, max(horizons) + 1)):
                raise ValueError(f'Incomplete weekly path for {profile} member {member}')
            first, balances, guards = player_economy(path, rules, horizons, milestones)
            for row in path:
                weeks[row['week']].append(row)
            for week, balance in balances.items():
                snapshots[week].append(balance)
            for key in targets:
                times[key].append(first.get(key))
            for key, count in guards.items():
                checks[key] += count

        all_weeks = [row for members in weeks.values() for row in members]
        summaries[profile] = {**summarize_weeks(all_weeks, rules['tiers']),
                              **behavior_counts(all_weeks), **checks}
        for week, members in sorted(weeks.items()):
            tables['weekly'].append({'profile': profile, 'week': week,
                                     **summarize_weeks(members, rules['tiers'])})
        for week in horizons:
            balances = snapshots[week]
            result = dict(profile=profile, week=week, members=len(balances),
                          all_bought_n=sum(row['all_bought'] for row in balances))
            for field in ('saved_sand', 'after_shop', 'exp_total', 'bond_total', 'owned'):
                result.update(distribution(balances, field))
            tables['economy'].append(result)
        for (metric, target), hits in times.items():
            reached = [week for week in hits if week is not None]
            tables['timing'].append(dict(profile=profile, metric=metric, target=target,
                                         threshold=targets[metric, target], members=len(hits),
                                         reached_n=len(reached), first_week=min(reached, default=None),
                                         week_p50=percentile(hits, 50), week_p90=percentile(hits, 90)))
        tables['tasks'].extend(summarize_tasks(profile, all_weeks))
    return tables, summaries
