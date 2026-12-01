import copy
from datetime import datetime, timedelta, timezone
import unittest

from taiko_bot.recommendation_pilot.actionability import (
    evaluate, compose_priority, target_hash, POLICY_VERSION, PREDICTION_MODEL,
    PREDICTION_RULE, LOAD_FIT_EVALUATOR, SCOPE_FIELDS,
)


def score_fixture():
    as_of = datetime(2026, 11, 29, 12, tzinfo=timezone(timedelta(hours=8)))
    stamp = as_of.isoformat()
    action = dict(intent="score_improvement", subtype="score_target", target_score=950000,
                  horizon="near_term", canonicalChartId="synthetic:1:4", catalogRevision="catalog-1",
                  sourceHash="source-1", scoreRevision="score-1", portfolioRevision="portfolio-1",
                  region="CN", profile="synthetic-profile", chartRevision="chart-1")
    action["targetHash"] = target_hash(action)
    evidence = dict(scope={key: action[key] for key in SCOPE_FIELDS}, identityVerified=True,
                    targetSupported=True, availability="active", evidenceRefs=["synthetic-evidence-1"], knownAt=stamp,
                    rating=dict(sampleCount=25, modelVersion="v1", scoreRevision="score-1"),
                    prediction=dict(modelVersion=PREDICTION_MODEL, sufficiencyRuleRef=PREDICTION_RULE,
                                    stableNeighborCount=5, pbNeighborCount=4, poolKind="same_difficulty",
                                    poolCount=None, targetIdentityExcluded=True, dataSufficiency="ok",
                                    featureCutoff=stamp, generatedAt=stamp, knownAt=stamp,
                                    scoreRevision="score-1", canonicalChartId="synthetic:1:4"),
                    estimate=dict(currentBestScore=900000, stableScore=960000, pbScore=990000,
                                  scoreUpperBound=1200000, reliability=.8))
    return action, evidence, as_of


def crown_fixture(subtype="full_combo"):
    action, evidence, as_of = score_fixture()
    action.update(intent="crown_completion", subtype=subtype, target={"kind": "crown", "crown": subtype})
    action.pop("target_score")
    action["targetHash"] = target_hash(action)
    for key in ("rating", "prediction", "estimate"):
        evidence.pop(key)
    evidence.update(recordSemantics="verified_attempt",
                    crown=dict(current={subtype: False}, platform="CN", mode="normal"),
                    attemptWindow=dict(complete=True, **{"from": (as_of - timedelta(days=30)).isoformat(),
                                                       "to": as_of.isoformat()}), attempts=[])
    for index in range(3):
        stamp = (as_of - timedelta(days=index)).isoformat()
        evidence["attempts"].append(dict(attemptId=f"synthetic-attempt-{index}", occurredAt=stamp,
                                        knownAt=stamp, scope=copy.deepcopy(evidence["scope"]),
                                        platform="CN", mode="normal", good=498, ok=1, ng=1, total=500,
                                        combo=499, comboAttemptId=f"synthetic-attempt-{index}"))
    return action, evidence, as_of


def training_fixture():
    action, evidence, as_of = score_fixture()
    action.update(intent="dimension_training", subtype="dimension_practice", target={"dimension": "stamina"})
    action.pop("target_score")
    action["targetHash"] = target_hash(action)
    evidence["loadFit"] = dict(evaluatorId=LOAD_FIT_EVALUATOR, policyVersion=POLICY_VERSION,
                               targetHash=action["targetHash"], target_score=950000)
    evidence["training"] = dict(dimension="stamina", modelVersion="v1", scoreRevision="score-1",
                                globalConsistency="consistent", dimensionConsistency="consistent", value=8.5,
                                basis="explicit_user_focus", focusRef="explicit:stamina",
                                feature=dict(dimension="stamina", verified=True, sourceRef="chart-features:1",
                                             featureRevision="feature-v1"))
    return action, evidence, as_of


class ActionabilityTests(unittest.TestCase):
    def test_score_ready_stretch_and_boundaries(self):
        a, e, now = score_fixture()
        for score, expected in [(960000, "ready_now"), (979200, "reasonable_stretch"),
                                (979201, "not_actionable"), (900000, "not_actionable")]:
            with self.subTest(score=score):
                a["target_score"] = score
                a["targetHash"] = target_hash(a)
                self.assertEqual(evaluate(a, e, as_of=now)["readiness"], expected)

    def test_score_distinguishes_rating_and_prediction_samples(self):
        for location, key, value in [("rating", "sampleCount", 19), ("prediction", "stableNeighborCount", None),
                                      ("prediction", "stableNeighborCount", 0), ("prediction", "targetIdentityExcluded", False),
                                      ("prediction", "modelVersion", "unknown"), ("prediction", "poolKind", "unknown"),
                                      ("prediction", "dataSufficiency", "sparse"), ("estimate", "stableScore", None),
                                      ("estimate", "reliability", .59)]:
            a, e, now = score_fixture()
            e[location][key] = value
            with self.subTest(key=key, value=value):
                self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "not_actionable")
        a, e, now = score_fixture()
        e["prediction"]["stableNeighborCount"] = 1
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "ready_now")
        e["prediction"]["pbNeighborCount"] = None
        a["target_score"] = 970000
        a["targetHash"] = target_hash(a)
        self.assertIn("prediction.pbNeighborCount", evaluate(a, e, as_of=now)["missingEvidence"])

    def test_score_staleness_identity_hash_and_no_history_requirement(self):
        a, e, now = score_fixture()
        original = copy.deepcopy((a, e))
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "ready_now")
        self.assertEqual((a, e), original)
        for key in SCOPE_FIELDS:
            changed = copy.deepcopy(e)
            changed["scope"][key] = "wrong"
            self.assertEqual(evaluate(a, changed, as_of=now)["readiness"], "not_actionable")
        e["prediction"]["featureCutoff"] = (now - timedelta(days=30, seconds=1)).isoformat()
        self.assertIn("EVIDENCE_STALE", evaluate(a, e, as_of=now)["reasonCodes"])
        e["prediction"]["featureCutoff"] = now.isoformat()
        a["target_score"] -= 1
        self.assertIn("targetHash", evaluate(a, e, as_of=now)["missingEvidence"])

    def test_score_pb_has_exact_baseline_plus_one_semantics(self):
        a, e, now = score_fixture()
        a["subtype"] = "score_pb"
        for score, expected in [(900001, "ready_now"), (900002, "not_actionable")]:
            a["target_score"] = score
            a["targetHash"] = target_hash(a)
            self.assertEqual(evaluate(a, e, as_of=now)["readiness"], expected)

    def test_score_bounds_reject_impossible_estimates_and_boolean_targets(self):
        for field, value in [("stableScore", 1200001), ("pbScore", 1200001),
                             ("currentBestScore", 1200001), ("pbScore", 950000),
                             ("stableScore", True), ("pbScore", 990000.5)]:
            a, e, now = score_fixture()
            e["estimate"][field] = value
            with self.subTest(field=field, value=value):
                self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "not_actionable")
        a, e, now = score_fixture()
        for target in (True, 950000.5):
            a["target_score"] = target
            a["targetHash"] = target_hash(a)
            self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "not_actionable")

    def test_crown_snapshots_and_cohort_never_substitute_for_attempts(self):
        a, e, now = crown_fixture()
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "ready_now")
        e["recordSemantics"] = "aggregate_or_unknown"
        e["cohort"] = {"FC": .99}
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "not_actionable")
        self.assertIn("AGGREGATE_NOT_ATTEMPT", evaluate(a, e, as_of=now)["reasonCodes"])

    def test_crown_fc_df_near_and_stretch_boundaries(self):
        a, e, now = crown_fixture()
        e["attempts"] = e["attempts"][:2]
        e["attempts"][0].update(ng=3, good=496, combo=497)
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "reasonable_stretch")
        e["attempts"][0].update(ng=4, good=495, combo=496)
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "not_actionable")
        a, e, now = crown_fixture("dondaful_combo")
        for attempt in e["attempts"]:
            attempt.update(ng=0, ok=2, good=498)
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "ready_now")
        e["attempts"][0].update(ng=1, ok=4, good=495)
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "reasonable_stretch")

    def test_crown_distinct_identity_time_and_completion(self):
        for mutation in ("duplicate", "stale", "scope", "owned", "incomplete-window", "combo"):
            a, e, now = crown_fixture()
            if mutation == "duplicate":
                e["attempts"][1]["attemptId"] = e["attempts"][0]["attemptId"]
            elif mutation == "stale":
                e["attempts"][0]["occurredAt"] = (now - timedelta(days=31)).isoformat()
            elif mutation == "scope":
                e["attempts"][0]["scope"]["catalogRevision"] = "wrong"
            elif mutation == "owned":
                e["crown"]["current"]["full_combo"] = True
            elif mutation == "incomplete-window":
                e["attemptWindow"]["complete"] = False
            else:
                e["attempts"][0]["comboAttemptId"] = "aggregate-max"
            with self.subTest(mutation=mutation):
                self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "not_actionable")

    def test_training_explicit_focus_and_load_do_not_claim_weakness(self):
        a, e, now = training_fixture()
        result = evaluate(a, e, as_of=now)
        self.assertEqual(result["readiness"], "ready_now")
        self.assertIn("PRACTICE_NOT_ABILITY_GAIN", result["limitations"])
        e["training"]["basis"] = "lowest_dimension"
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "not_actionable")
        e["training"]["basis"] = "explicit_user_focus"
        e["training"]["feature"]["verified"] = False
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "not_actionable")

    def test_discovery_interest_not_ready_and_complete_coverage_for_level(self):
        a, e, now = score_fixture()
        a.update(intent="discovery", subtype="interest_discovery", target={"kind": "explore_chart"}, difficulty=4)
        a["targetHash"] = target_hash(a)
        e["relevanceRef"] = "explicit-interest"
        result = evaluate(a, e, as_of=now)
        self.assertEqual(result["readiness"], "not_actionable")
        self.assertEqual(result["confidence"]["level"], "high")
        self.assertEqual(result["evaluationScope"], "interest_relevance")
        a["subtype"] = "level_matched_discovery"
        a["targetHash"] = target_hash(a)
        e["loadFit"] = dict(evaluatorId=LOAD_FIT_EVALUATOR, policyVersion=POLICY_VERSION,
                            targetHash=a["targetHash"], target_score=950000)
        e["coverage"] = dict(completeness="complete", absenceSemantics="unplayed", queryExecuted=True,
                             noFilters=True, recordPresent=False, difficultyScope=[4],
                             **{"from": (now - timedelta(days=10)).isoformat(), "to": now.isoformat()})
        e["estimate"]["currentBestScore"] = None
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "ready_now")
        e["coverage"]["completeness"] = "partial"
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "not_actionable")

    def test_task_and_unknown_evaluator_fail_closed(self):
        a, e, now = score_fixture()
        a.update(intent="challenge", subtype="dan_task", target={"taskId": "synthetic-task"})
        a["targetHash"] = target_hash(a)
        result = evaluate(a, e, as_of=now)
        self.assertEqual(result["readiness"], "not_actionable")
        self.assertIn("TASK_DEFINITION_MISSING", result["reasonCodes"])
        a["subtype"] = "unknown"
        a["targetHash"] = target_hash(a)
        self.assertEqual(evaluate(a, e, as_of=now)["readiness"], "not_actionable")
        with self.assertRaises(ValueError):
            evaluate(a, e, as_of=now.replace(tzinfo=None))

    def test_priority_final_page_dedup_shortfall_and_empty(self):
        rows = []
        for index in range(9):
            a, e, now = score_fixture()
            a["target_score"] = 950000 if index == 0 else 970000
            a["targetHash"] = target_hash(a)
            rows.append(dict(action=a, actionability=evaluate(a, e, as_of=now), familyId=str(index)))
        original = copy.deepcopy(rows)
        result = compose_priority(rows, limit=5)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["actionability"]["readiness"], "ready_now")
        self.assertEqual(compose_priority(rows[1:]), [])
        self.assertEqual(compose_priority(result[1:]), [])
        self.assertEqual(rows, original)
        mutated = copy.deepcopy(rows)
        mutated[0]["action"]["target_score"] = 1100000
        self.assertEqual(compose_priority(mutated), [])
        rows[1]["familyId"] = "0"
        self.assertEqual([r["familyId"] for r in compose_priority(rows)], ["0", "2"])
        rows[0]["action"]["horizon"] = "long_term"
        self.assertEqual(compose_priority(rows), [])
        self.assertEqual(compose_priority([]), [])


if __name__ == "__main__":
    unittest.main()
