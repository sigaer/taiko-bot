"""Offline weekly valuation for already verified synthetic opportunities.

Tasks are frozen chart-level test inputs. This module has no authorization,
score parsing, recommendation, player storage or message delivery entry point.
"""

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


RULE_FILE = Path(__file__).resolve().parents[2] / "config/makina/rules.v1.json"


def load_rules() -> dict:
    rules = json.loads(RULE_FILE.read_text(encoding="utf-8"))
    thresholds = [tier["growth"] for tier in rules["tiers"]]
    if thresholds != sorted(set(thresholds)) or thresholds[-1] != rules["normalized_scale"]:
        raise ValueError("Weekly thresholds must increase through the normalization scale")
    counts = len(rules["categories"]) + 1
    for key in ("bond_by_category_count", "variety_by_category_count"):
        if len(rules[key]) != counts:
            raise ValueError(f"{key} must cover every possible category count")
    if rules["achievement_sand"] != 0:
        raise ValueError("A new achievement faucet needs modeled attainment events")
    return rules


@dataclass(frozen=True)
class Task:
    category: str
    chart: str
    kind: str
    before: int | None = None
    after: int | None = None


def _score_points(config: dict, tasks: list[Task]) -> int:
    """Value PB → FLAG upgrades once. Keep distinct charts within both quotas."""
    pb = {task.chart for task in tasks if task.kind == "pb"}
    flag = {task.chart for task in tasks if task.kind == "flag"}
    limits = config["limits"]
    rewards = config["rewards"]
    flag_count = min(len(flag), limits["flag"])
    # Allocate FLAG-only charts first. An unused PB on another chart remains
    # creditable even when an extra FLAG on that chart exceeds the FLAG quota.
    upgraded_pb = max(0, flag_count - len(flag - pb))
    pb_count = min(len(pb) - upgraded_pb, limits["pb"])
    return flag_count * rewards["flag"] + pb_count * rewards["pb"]


def _consistent_targets(rules: dict, issued: list[Task]) -> set[Task]:
    """A missing or regressing frozen crown baseline quarantines that chart's crowns."""
    offered = set(issued)
    stages = len(rules["categories"]["crown"]["cumulative"])
    unknown = {task.chart for task in offered if task.category == "crown"
               and (task.kind != "milestone" or type(task.before) is not int
                    or type(task.after) is not int or not 0 <= task.before <= task.after < stages)}
    return {task for task in offered if task.category != "crown" or task.chart not in unknown}


def _crown_points(config: dict, tasks: list[Task], seen: dict[str, int]) -> int:
    """Credit only evidenced intervals above the account's permanent high water."""
    values = config["cumulative"]
    points = 0
    for task in sorted(tasks, key=lambda item: (item.chart, item.before, item.after)):
        previous = seen.get(task.chart, task.before)
        if type(previous) is not int or not 0 <= previous < len(values):
            continue
        floor = max(previous, task.before)
        if task.after > floor:
            points += values[task.after] - values[floor]
            # Observe every milestone even when later cropped by the weekly cap.
            seen[task.chart] = task.after
    return points


def _task_points(config: dict, tasks: list[Task]) -> int:
    by_chart = {}
    for task in tasks:
        reward = config["rewards"].get(task.kind, 0)
        by_chart[task.chart] = max(reward, by_chart.get(task.chart, 0))
    return sum(sorted(by_chart.values(), reverse=True)[:config["limit"]])


def _points_by_category(rules: dict, tasks: set[Task], seen: dict[str, int]) -> dict:
    groups = defaultdict(list)
    for task in tasks:
        if isinstance(task.chart, str) and task.chart:
            groups[task.category].append(task)
    points = {}
    for category, config in rules["categories"].items():
        group = groups[category]
        if category == "score_growth":
            value = _score_points(config, group)
        elif category == "crown":
            value = _crown_points(config, group, seen)
        else:
            value = _task_points(config, group)
        points[category] = min(config["cap"], value)
    return points


def evaluate_week(rules: dict, issued: list[Task], completed: list[Task],
                  crown_seen: dict[str, int]) -> dict:
    """Value one final synthetic cycle and carry its crowns into the following week.

    Call once per cycle using its starting crown state. Identical/reordered inputs
    can be replayed against a copy of that starting state for a comparison.
    """
    offered = _consistent_targets(rules, issued)
    caps = _points_by_category(rules, offered, crown_seen.copy())
    points = _points_by_category(rules, offered.intersection(completed), crown_seen)
    active = [category for category, value in caps.items() if value > 0]
    completed_count = sum(value > 0 for value in points.values())
    variety = rules["variety_by_category_count"]
    variety_cap = variety[len(active)]
    variety_points = variety[completed_count]
    raw_cap = sum(caps.values()) + variety_cap
    raw_earned = sum(points.values()) + variety_points
    scale = rules["normalized_scale"]
    progress = min(scale, raw_earned * scale // raw_cap) if raw_cap else 0
    growth = progress
    tiers = rules["tiers"]
    quality_rule = rules["quality"]
    if len(active) >= quality_rule["full_min_categories"]:
        quality = "full"
    elif len(active) >= quality_rule["limited_min_categories"]:
        quality = "limited"
        tiers = tiers[:quality_rule["limited_max_tiers"]]
        growth = min(progress, tiers[-1]["growth"])
    else:
        quality = "insufficient"
        tiers = []
    paid = [tier for tier in tiers if tier["growth"] <= growth]
    return {
        "rule_version": rules["version"],
        "normalization_version": rules["normalization_version"],
        "raw_cap": raw_cap,
        "raw_earned": raw_earned,
        "normalized_growth": growth,
        "normalized_unclamped": progress,
        "cycle_quality": quality,
        "active_categories": active,
        "category_caps": caps,
        "points": points,
        "variety_cap": variety_cap,
        "variety_points": variety_points,
        "paid_tiers": len(paid),
        "exp": sum(tier["exp"] for tier in paid),
        "sand": sum(tier["sand"] for tier in paid),
        "bond": rules["bond_by_category_count"][completed_count],
    }
