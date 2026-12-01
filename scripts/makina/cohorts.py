"""Generate fictional, already-qualified opportunities for the offline balance experiment.

Each account has an independent catalog, permanent crown high water and seeded
behavior stream. Numeric scenario assumptions describe these fixtures only.
"""

import json
from pathlib import Path
from random import Random

from .rules import Task, evaluate_week


def load_scenarios() -> dict:
    path = Path(__file__).with_name("scenarios.v1.json")
    config = json.loads(path.read_text(encoding="utf-8"))
    profiles = config["profiles"]
    for key, profile in profiles.items():
        if "inherits" in profile:
            profiles[key] = profiles[profile["inherits"]] | profile
        for field in ("available", "complete"):
            rates = profiles[key][field]
            if len(rates) != len(config["categories"]) or not all(0 <= p <= 1 for p in rates):
                raise ValueError(f"{key}.{field} requires one probability per category")
    return config


def _draw(rng, candidates, slots, additional):
    """A nonempty synthetic source offers its first slot and may fill later ones."""
    if not candidates or not slots:
        return []
    count = 1 + sum(rng.random() < additional for _ in range(slots - 1))
    return rng.sample(sorted(candidates), min(count, len(candidates)))


def _base_tasks(rng, config, profile, rules, available, played, unseen, crowns):
    free = played.copy()
    tasks = []
    additional = config["additional_slot_probability"]
    categories = rules["categories"]
    final_crown = len(categories["crown"]["cumulative"]) - 1
    for category in config["categories"]:
        if category not in available or category == "commission":
            continue
        spec = categories[category]
        if category == "score_growth":
            limits = spec["limits"]
            # PB and FLAG goals may coexist on the same chart. Each chart
            # remains reserved to a single base track for the entire week.
            charts = _draw(rng, free, max(limits.values()), additional)
            for kind, limit in limits.items():
                tasks.extend(Task(category, chart, kind) for chart in charts[:limit])
        elif category == "crown":
            eligible = {c for c in free if crowns[c] < final_crown}
            charts = _draw(rng, eligible, config["crown_slots"], additional)
            for chart in charts:
                before = crowns[chart]
                after = before + 1
                if rng.random() < config["crown_skip_stage_probability"]:
                    after = rng.randint(after, final_crown)
                tasks.append(Task(category, chart, "milestone", before, after))
        elif category == "specialist":
            charts = _draw(rng, free, spec["limit"], additional)
            kinds = rng.choices(config["specialist_kinds"], profile["specialist_weights"], k=len(charts))
            tasks.extend(Task(category, chart, kind) for chart, kind in zip(charts, kinds))
        else:
            pool = unseen if category == "discovery" else free
            charts = _draw(rng, pool, spec["limit"], additional)
            kind, = spec["rewards"]
            tasks.extend(Task(category, chart, kind) for chart in charts)
        free.difference_update(charts)
    return tasks, free


def _replace_replay(plan, old, new, reserve, retired, used, limit):
    """QA fixture for a same-value, pending replay slot. One chart per fictional family."""
    if (used >= limit or old not in plan or new.chart not in reserve or
            new in retired or new.kind != old.kind or new.category != old.category):
        return False
    plan[plan.index(old)] = new
    reserve.remove(new.chart)
    retired.add(old)
    return True


def _probe_replacements(rng, plan, free, rules):
    replay = next((t for t in plan if t.category == "replay"), None)
    if replay is None or len(free) < 2:
        return set(), 0
    a, b = rng.sample(sorted(free), 2)
    new = Task("replay", a, "play")
    retired = set()
    limit = rules["replacement"]["free_per_category_week"]
    cross_category = Task("commission", a, "stretch")
    if _replace_replay(plan, replay, cross_category, free, retired, 0, limit):
        raise AssertionError("A replacement upgraded a replay into a commission")
    if not _replace_replay(plan, replay, new, free, retired, 0, limit):
        raise AssertionError("The legal same-value replacement was refused")
    spare = Task("replay", b, "play")
    if _replace_replay(plan, new, spare, free, retired, 1, limit):
        raise AssertionError("A second replacement was accepted in the same category")
    return retired, 2


def _commissions(rng, config, rules, tasks, free, available):
    """Map each commission to its underlying behavior, not a seventh activity type."""
    kinds = config["commission_kinds"][:rules["categories"]["commission"]["limit"]]
    linked = {}
    shared = [t for t in tasks if t.category in ("score_growth", "specialist", "crown")]
    independent_behaviors = [name for name in ("score_growth", "specialist", "crown") if name in available]
    for index, kind in enumerate(kinds):
        if index and rng.random() >= config["additional_slot_probability"]:
            continue
        base = None
        if shared and (not free or rng.random() < config["commission_shared_target_probability"]):
            base = rng.choice(shared)
            chart = base.chart
            behavior = base.behavior_category or base.category
            shared = [t for t in shared if t.chart != chart]
        elif free and independent_behaviors:
            chart = rng.choice(sorted(free))
            free.remove(chart)
            behavior = rng.choice(independent_behaviors)
        else:
            break
        commission = Task("commission", chart, kind, behavior_category=behavior)
        if base:
            linked[commission] = base
        tasks.append(commission)
    return linked


def _completion(rng, plan, rates, effort, delisted, linked):
    done = set()
    for task in plan:
        if task.chart in delisted:
            continue
        # A linked commission uses the very same evidence as its frozen base
        # goal. Other distinct tasks draw independent synthetic evidence.
        if task in linked:
            if linked[task] in done:
                done.add(task)
        elif rng.random() < rates[task.behavior_category or task.category] * effort:
            done.add(task)
    return [task for task in plan if task in done]


def _replay_projection(rules, week, plan, done, previous, retired, crowns_before, clean, crowns, copies,
                       invalidated=()):
    # A replay of an old cycle can name the same chart and kind as a current
    # task. Preserve synthetic cycle identity through the eligibility check.
    packets = [(week - 1, task) for task in previous]
    packets.extend((week, task) for task in retired)
    packets.extend((week, task) for _ in range(copies) for task in done)
    # A rank promotion can be reported again as a PB event on the same chart.
    issued = set(plan)
    for task in done:
        if task.category == "score_growth" and task.kind == "flag":
            pb = Task("score_growth", task.chart, "pb")
            if pb in issued:
                packets.append((week, pb))
    projected = done + [task for origin, task in packets if origin == week]
    shadow = evaluate_week(rules, plan, projected, crowns_before, invalidated=invalidated)
    gain = max([0] + [shadow[k] - clean[k] for k in ("raw_earned", "exp", "sand", "bond")])
    if shadow != clean or crowns_before != crowns:
        raise AssertionError(f"Inflated claims changed a synthetic projection at week {week}: {gain}")
    return len(packets), gain


def _counts(categories, tasks):
    result = dict.fromkeys(categories, 0)
    for task in tasks:
        result[task.category] += 1
    return result


def simulate_player(rules, scenarios, profile: str, member: int):
    settings = scenarios["profiles"][profile]
    rng = Random(f"{scenarios['seed']}:{profile}:{member}")
    categories = scenarios["categories"]
    rates = dict(zip(categories, settings["complete"]))
    baseline = settings["baseline_charts"]
    catalog = [f"synthetic-{i}" for i in range(baseline + settings["unplayed_charts"])]
    played = set(catalog[:baseline])
    unseen = set(catalog[baseline:])
    stages = scenarios["crown_initial_stage_weights"]
    crowns = dict(zip(catalog[:baseline], rng.choices(range(len(stages)), stages, k=baseline)))
    player_effort = rng.uniform(*scenarios["member_activity_range"])
    previous_plan = set()
    previous_done = []
    offline_range = settings.get("offline_weeks_inclusive")
    for week in range(1, max(scenarios["horizons"]) + 1):
        offline = bool(offline_range and offline_range[0] <= week <= offline_range[1])
        available = set()
        source = "offline" if offline else "unknown"
        if not offline and rng.random() >= scenarios["unverified_source_probability"]:
            source = "hiroba_interval" if rng.random() < scenarios["hiroba_share_of_verified_weeks"] else "wahlap"
            available = {c for c, p in zip(categories, settings["available"]) if rng.random() < p}
            if source == "hiroba_interval":
                available.discard("discovery")
        plan, free = _base_tasks(rng, scenarios, settings, rules, available, played, unseen, crowns)
        stress = settings.get("exercise_replays", False)
        retired, attempts = _probe_replacements(rng, plan, free, rules) if stress else (set(), 0)
        linked = _commissions(rng, scenarios, rules, plan, free, available) if "commission" in available else {}
        # System-side delisting removes the affected task budget. Player abandonment
        # is not passed as invalidation and therefore remains in the denominator.
        delisted = {c for c in sorted({t.chart for t in plan})
                    if rng.random() < scenarios["delist_probability_per_issued_chart_week"]}
        invalidated = {t for t in plan if t.chart in delisted}
        effort = player_effort * rng.uniform(*scenarios["weekly_activity_range"])
        done = _completion(rng, plan, rates, effort, delisted, linked)
        crowns_before = crowns.copy() if stress else None
        result = evaluate_week(rules, plan, done, crowns, invalidated=invalidated)
        gain = 0
        if stress:
            extra, gain = _replay_projection(rules, week, plan, done, previous_done, retired,
                                              crowns_before, result, crowns, scenarios["replay_copies"],
                                              invalidated=invalidated)
            attempts += extra
        discovered = {t.chart for t in done if t.category == "discovery"}
        played.update(discovered)
        crowns.update(dict.fromkeys(discovered, 0))
        unseen.difference_update(discovered | delisted)
        played.difference_update(delisted)
        yield dict(result, week=week, offline=offline, source=source,
                   issued=_counts(categories, plan), completed=_counts(categories, done),
                   invalid=_counts(categories, (t for t in plan if t.chart in delisted)),
                   repeated=_counts(categories, (t for t in plan if t in previous_plan)),
                   abuse_attempts=attempts, abuse_gain=gain)
        previous_plan = set(plan)
        previous_done = done
