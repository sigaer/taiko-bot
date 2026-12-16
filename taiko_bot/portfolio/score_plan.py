"""Plan independent R3 predictions without changing training or output order."""
from dataclasses import dataclass

from taiko_bot.recommendation_pilot.intelligence_r19 import allowed_family, bucket, context_for


@dataclass
class Fold:
    fit: set
    chosen: list
    groups: list


def folds(rows, families, reviewed):
    chosen = {}
    for row in rows:
        chosen.setdefault(context_for(row['familyId'], reviewed), []).append(row)
    result = {}
    for name in sorted(chosen):
        outer = {f for f in families if allowed_family(f, name, reviewed)}
        fit = {f for f in outer if bucket(f, 'r19-calibration-role', 5) < 3}
        inner = [set() for _ in range(3)]
        for family in fit:
            inner[bucket(family, 'r19-inner-residual', 3)].add(family)
        groups = []
        for excluded in [outer - fit, *inner]:
            groups.append(([r for r in rows if r['familyId'] in excluded], fit - excluded))
        result[name] = Fold(fit, chosen[name], groups)
    return result


def prediction_jobs(plan):
    # Evaluation is usually twice as large as any outer training fold. Balance
    # the independent fits by row count, retaining the complete split for each.
    jobs = {}
    for name, fold in plan.items():
        for index, (subset, allowed) in enumerate(fold.groups):
            jobs[name, index] = (subset, allowed, False)
        jobs[name, 'display'] = (fold.chosen, fold.fit, True)
    return jobs
