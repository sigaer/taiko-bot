"""Bot adapter for the existing B4 type-specific actionability contract.

Policy thresholds are from taiko-viewer 8bc37c36f06d3a13434a5b51f9ce255790492cd5,
docs/batch4/{type-specific-evaluation,priority-actionability-contract}.md.
This evaluates supplied, scoped evidence; it does not predict scores or manufacture
attempts from PB snapshots. Evidence scope binds *all* supplied evidence to the
action; adapters must verify that binding before setting identityVerified.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
import math
import hashlib
import json

POLICY_VERSION = "bot-r1.1:b4-actionability/1"
PREDICTION_MODEL = "core-estimator/1"
PREDICTION_RULE = "core-estimator/pool-distance-extrapolation/1"
LOAD_FIT_EVALUATOR = "b4-score-load-fit/1"
SCOPE_FIELDS = ("profile", "region", "canonicalChartId", "catalogRevision",
                "sourceHash", "scoreRevision", "portfolioRevision")
SUBTYPES = {
    "score_pb": "score_improvement", "score_target": "score_improvement",
    "rank_upgrade": "score_improvement", "clear": "crown_completion",
    "full_combo": "crown_completion", "dondaful_combo": "crown_completion",
    "ng_reduction": "crown_completion", "dimension_practice": "dimension_training",
    "interest_discovery": "discovery", "level_matched_discovery": "discovery",
    "dan_task": "challenge", "event_task": "challenge",
}
DIMENSIONS = ("big_song", "stamina", "speed", "accuracy_power", "rhythm", "complex")
LIMITATIONS = {
    "score_improvement": ["MODEL_ESTIMATE_NOT_ATTEMPT_DISTRIBUTION", "CONFIDENCE_NOT_SUCCESS_PROBABILITY"],
    "crown_completion": ["NEAR_EVIDENCE_NOT_CROWN_PROBABILITY", "STATE_TRANSITION_NOT_SESSION"],
    "dimension_training": ["PRACTICE_NOT_ABILITY_GAIN", "SIX_DIMENSION_ONLY"],
    "discovery": ["ABSENCE_SCOPED_TO_SOURCE", "EXPLORE_NOT_PLAYED"],
    "challenge": ["CHART_PROGRESS_NOT_TASK_CLEAR", "TASK_VERSION_SCOPED"],
}


def target_hash(action):
    """Bind the concrete target and its complete supplied context, excluding itself."""
    return hashlib.sha256(json.dumps({key: value for key, value in action.items() if key != "targetHash"},
                                    ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode("utf-8")).hexdigest()


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _count(value, minimum=0):
    return type(value) is int and minimum <= value <= 2**53 - 1


def _time(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
        return parsed if isinstance(parsed, datetime) and parsed.tzinfo is not None and parsed.utcoffset() is not None else None
    except (ValueError, TypeError, OverflowError):
        return None


def _mapping(value):
    return value if isinstance(value, dict) else {}


class _Check:
    def __init__(self):
        self.reasons = []
        self.missing = []

    def fail(self, reason, missing=None):
        if reason not in self.reasons:
            self.reasons.append(reason)
        if missing and missing not in self.missing:
            self.missing.append(missing)


def _score(action, evidence, as_of, check, threshold=None, require_current=True,
           prediction_contract=(PREDICTION_MODEL, PREDICTION_RULE)):
    """Existing B4 score gate; Rating rows and target neighbors are independent."""
    rating = _mapping(evidence.get("rating"))
    prediction = _mapping(evidence.get("prediction"))
    estimate = _mapping(evidence.get("estimate"))
    if not _count(rating.get("sampleCount"), 20):
        check.fail("RATING_SAMPLE_INSUFFICIENT", "rating.sampleCount")
    if not rating.get("modelVersion") or rating.get("scoreRevision") != action.get("scoreRevision"):
        check.fail("EVIDENCE_SCOPE_MISMATCH", "rating.provenance")
    if (prediction.get("modelVersion") != prediction_contract[0]
            or prediction.get("sufficiencyRuleRef") != prediction_contract[1]
            or prediction.get("poolKind") not in ("same_difficulty", "pooled")):
        check.fail("EVALUATOR_UNREGISTERED", "prediction.sufficiencyRuleRef")
    if (prediction.get("scoreRevision") != action.get("scoreRevision")
            or prediction.get("canonicalChartId") != action.get("canonicalChartId")):
        check.fail("EVIDENCE_SCOPE_MISMATCH", "prediction.provenance")
    if prediction.get("stableNeighborCount") is None or prediction.get("targetIdentityExcluded") is None:
        check.fail("PREDICTION_SAMPLE_EVIDENCE_MISSING", "predictionSamples")
    elif (not _count(prediction.get("stableNeighborCount"), 1)
          or prediction.get("targetIdentityExcluded") is not True
          or prediction.get("dataSufficiency") != "ok"):
        check.fail("PREDICTION_SAMPLE_INSUFFICIENT")
    pool = prediction.get("poolCount")
    if pool is not None and (not _count(pool) or any(
            not _count(prediction.get(key)) or prediction[key] > pool
            for key in ("stableNeighborCount", "pbNeighborCount") if prediction.get(key) is not None)):
        check.fail("PREDICTION_SAMPLE_INSUFFICIENT")
    cutoff, generated, known = (_time(prediction.get(k)) for k in ("featureCutoff", "generatedAt", "knownAt"))
    if not cutoff or not generated or not known:
        check.fail("EVIDENCE_MISSING", "prediction.timestamps")
    elif not cutoff <= generated <= known <= as_of:
        check.fail("EVIDENCE_FUTURE")
    elif as_of - cutoff > timedelta(days=30):
        check.fail("EVIDENCE_STALE")
    reliability = estimate.get("reliability")
    stable, pb = estimate.get("stableScore"), estimate.get("pbScore")
    if not _count(stable, 1) or not _number(reliability) or not .6 <= reliability <= 1:
        check.fail("SCORE_PB_ONLY" if _count(pb, 1) else "EVIDENCE_MISSING", "estimate.stableScore/reliability")
    target = _mapping(action.get("target"))
    if threshold is None:
        threshold = action.get("target_score", target.get("threshold"))
    current = estimate.get("currentBestScore")
    upper = estimate.get("scoreUpperBound")
    if (not _count(threshold, 1) or not _count(upper, 1) or threshold > upper
            or (require_current and not _count(current))):
        check.fail("SCORE_TARGET_INVALID", "target/currentBestScore/scoreUpperBound")
    if _count(upper, 1):
        if any(value is not None and (not _count(value) or value > upper) for value in (current, stable, pb)):
            check.fail("SCORE_TARGET_INVALID", "estimate.scoreBounds")
        if _count(stable) and _count(pb) and stable > pb:
            check.fail("SCORE_TARGET_INVALID", "estimate.stablePbOrder")
    if require_current and _count(current) and _count(threshold, 1) and threshold <= current:
        check.fail("TARGET_ALREADY_MET")
    if action.get("subtype") == "score_pb" and _count(current) and threshold != current + 1:
        check.fail("SCORE_TARGET_BINDING_MISMATCH")
    if action.get("subtype") == "rank_upgrade":
        mapping = _mapping(evidence.get("rankRequirement"))
        if not mapping.get("authorityRef") or mapping.get("rank") != target.get("rank") or mapping.get("scoreThreshold") != threshold:
            check.fail("SCORE_RANK_MAPPING_MISSING", "rankRequirement")
    if check.reasons:
        return "not_actionable"
    if threshold <= stable:
        return "ready_now"
    if prediction.get("pbNeighborCount") is None:
        check.fail("PREDICTION_SAMPLE_EVIDENCE_MISSING", "prediction.pbNeighborCount")
    elif not _count(prediction.get("pbNeighborCount"), 1):
        check.fail("PREDICTION_SAMPLE_INSUFFICIENT")
    if not check.reasons and _count(pb, 1) and threshold <= pb and (threshold - stable) / stable <= .02:
        return "reasonable_stretch"
    check.fail("TARGET_UNSUPPORTED")
    return "not_actionable"


def _crown(action, evidence, as_of, check):
    subtype = action["subtype"]
    crown = _mapping(evidence.get("crown"))
    window = _mapping(evidence.get("attemptWindow"))
    current = _mapping(crown.get("current"))
    if evidence.get("recordSemantics") != "verified_attempt":
        check.fail("AGGREGATE_NOT_ATTEMPT", "attempt.judgementSemantics")
    if subtype != "ng_reduction":
        owned = current.get(subtype)
        if owned is True or (subtype == "clear" and any(current.get(k) is True for k in ("full_combo", "dondaful_combo"))) or (subtype == "full_combo" and current.get("dondaful_combo") is True):
            check.fail("TARGET_ALREADY_MET")
        elif owned is not False:
            check.fail("EVIDENCE_MISSING", "crown.current")
    since, until = _time(window.get("from")), _time(window.get("to"))
    if (window.get("complete") is not True or not since or not until
            or until != as_of or since > as_of - timedelta(days=30)):
        check.fail("CROWN_ATTEMPTS_MISSING", "attemptWindow")
    attempts = evidence.get("attempts")
    if not isinstance(attempts, list) or not 2 <= len(attempts) <= 1000:
        check.fail("CROWN_ATTEMPTS_MISSING", "attempt.identity")
        return "not_actionable"
    validated = []
    ids = set()
    for attempt in attempts:
        a = _mapping(attempt)
        occurred, known = _time(a.get("occurredAt")), _time(a.get("knownAt"))
        if not isinstance(a.get("attemptId"), str) or not a["attemptId"] or a["attemptId"] in ids:
            check.fail("CROWN_ATTEMPTS_MISSING", "attempt.identity")
        ids.add(a.get("attemptId") if isinstance(a.get("attemptId"), str) else "")
        if not occurred or not known or not occurred <= known <= as_of or as_of - occurred > timedelta(days=30):
            check.fail("EVIDENCE_STALE", "attempt.timestamps")
        if a.get("scope") != evidence.get("scope") or not crown.get("platform") or not crown.get("mode") or any(a.get(k) != crown[k] for k in ("platform", "mode") if k in crown):
            check.fail("EVIDENCE_SCOPE_MISMATCH", "attempt.scope")
        if subtype != "clear" and (not all(_count(a.get(k)) for k in ("good", "ok", "ng"))
                or not _count(a.get("total"), 1) or sum(a.get(k, 0) for k in ("good", "ok", "ng") if _count(a.get(k))) != a.get("total")):
            check.fail("JUDGEMENT_SEMANTICS_UNKNOWN", "attempt.judgements")
        if subtype == "full_combo" and (a.get("comboAttemptId") != a.get("attemptId") or not _count(a.get("combo")) or not _count(a.get("total")) or a["combo"] > a["total"]):
            check.fail("JUDGEMENT_SEMANTICS_UNKNOWN", "attempt.combo")
        if occurred:
            validated.append((occurred, a))
    baseline = _mapping(crown.get("baseline"))
    if subtype == "ng_reduction" and (not _count(baseline.get("ng"), 1) or not _count(baseline.get("total"), 1)
            or current.get("total") != baseline.get("total")
            or _mapping(action.get("target")).get("threshold") != baseline.get("ng", 0) - 1
            or any(a.get("total") != baseline.get("total") for _, a in validated)):
        check.fail("CROWN_BASELINE_INCOMPARABLE", "baseline.comparableTotal")
    if check.reasons:
        return "not_actionable"
    recent = sorted(validated, key=lambda item: (item[0], item[1]["attemptId"]), reverse=True)[:3]

    def near(a, loose=False):
        if subtype == "full_combo":
            return a["ng"] <= (3 if loose else 1)
        if subtype == "dondaful_combo":
            return a["ng"] <= 1 and a["ok"] + a["ng"] <= 5 if loose else a["ng"] == 0 and a["ok"] <= 2
        if subtype == "ng_reduction":
            return a["ng"] <= baseline["ng"] - 1
        values = [a.get(k) for k in ("gauge", "gaugeMin", "gaugeMax", "clearRequirement")]
        if not all(_number(x) for x in values) or not a.get("requirementRef"):
            check.fail("CROWN_REQUIREMENT_UNKNOWN", "clear.requirement")
            return False
        gauge, low, high, requirement = values
        return (low < high and low <= gauge <= high and low <= requirement <= high
                and a.get("otherClearConditionsKnown") is True and a.get("otherClearConditionsPassed") is True
                and max(0, requirement - gauge) <= .05 * (high - low))

    ready = len(recent) == 3 and len({date.astimezone(as_of.tzinfo).date() for date, _ in recent}) >= 2 and all(near(a) for _, a in recent)
    if check.reasons:
        return "not_actionable"
    if ready:
        return "ready_now"
    if near(recent[0][1], loose=True) and not check.reasons:
        return "reasonable_stretch"
    check.fail("TARGET_UNSUPPORTED")
    return "not_actionable"


def _load(action, evidence, as_of, check):
    load = _mapping(evidence.get("loadFit"))
    if load.get("evaluatorId") != LOAD_FIT_EVALUATOR or load.get("policyVersion") != POLICY_VERSION or load.get("targetHash") != action.get("targetHash"):
        check.fail("EVALUATOR_UNREGISTERED", "loadFit")
    return _score(action, evidence, as_of, check, threshold=load.get("target_score"), require_current=False)


def _dimension(action, evidence, as_of, check):
    dimension = _mapping(action.get("target")).get("dimension")
    training = _mapping(evidence.get("training"))
    rating = _mapping(evidence.get("rating"))
    feature = _mapping(training.get("feature"))
    if dimension not in DIMENSIONS or training.get("dimension") != dimension:
        check.fail("DIMENSION_PLAYER_MISSING", "training.dimension")
    if (training.get("modelVersion") != rating.get("modelVersion") or training.get("scoreRevision") != action.get("scoreRevision")
            or training.get("globalConsistency") != "consistent" or training.get("dimensionConsistency") != "consistent"
            or not _number(training.get("value")) or training.get("value", 0) <= 0):
        check.fail("DIMENSION_INCONSISTENT", "training.player")
    if (feature.get("dimension") != dimension or feature.get("verified") is not True
            or not feature.get("sourceRef") or not feature.get("featureRevision")):
        check.fail("DIMENSION_CHART_MISSING", "training.feature")
    if training.get("basis") != "explicit_user_focus" or not training.get("focusRef"):
        check.fail("DIMENSION_LOWEST_ONLY", "training.registeredWeaknessEvidenceOrExplicitFocus")
    return _load(action, evidence, as_of, check)


def _discovery(action, evidence, as_of, check):
    if not evidence.get("relevanceRef"):
        check.fail("DISCOVERY_RELEVANCE_MISSING", "relevanceRef")
    if action["subtype"] == "interest_discovery":
        return "not_actionable"
    coverage = _mapping(evidence.get("coverage"))
    since, until = _time(coverage.get("from")), _time(coverage.get("to"))
    if (coverage.get("completeness") != "complete" or coverage.get("absenceSemantics") != "unplayed"
            or coverage.get("queryExecuted") is not True or coverage.get("noFilters") is not True
            or type(coverage.get("recordPresent")) is not bool
            or action.get("difficulty") not in coverage.get("difficultyScope", [])
            or not since or not until or not since <= until <= as_of or until != _time(evidence.get("knownAt"))):
        check.fail("DISCOVERY_COVERAGE_UNKNOWN", "coverage")
    return _load(action, evidence, as_of, check)


def evaluate(action: dict, evidence: dict, *, as_of: datetime) -> dict:
    return _evaluate(action, evidence, as_of=as_of)


def _evaluate(action: dict, evidence: dict, *, as_of: datetime,
              prediction_contract=(PREDICTION_MODEL, PREDICTION_RULE)) -> dict:
    """Return B4 actionability; missing/unknown evidence never becomes stretch.

    Every source is bound by evidence.scope == the seven SCOPE_FIELDS of action.
    Score evidence uses rating, prediction and estimate dictionaries. Crown uses
    verified_attempt, a complete attemptWindow and individually scoped attempts.
    Training uses explicit focus + verified dimension + score load-fit. Discovery
    distinguishes interest from complete-coverage level matching. Task prediction
    remains unavailable until a dedicated task evaluator is registered.
    """
    if not isinstance(as_of, datetime) or not _time(as_of):
        raise ValueError("as_of must be timezone-aware")
    action, evidence = _mapping(action), _mapping(evidence)
    subtype, intent = action.get("subtype"), action.get("intent", action.get("intentType"))
    subtype = subtype if isinstance(subtype, str) else None
    intent = intent if isinstance(intent, str) else None
    check = _Check()
    if subtype not in SUBTYPES or SUBTYPES.get(subtype) != intent:
        check.fail("EVALUATOR_UNREGISTERED", "intent/subtype")
    scope = _mapping(evidence.get("scope"))
    if any(not isinstance(action.get(k), str) or not action[k] or action[k] != scope.get(k) for k in SCOPE_FIELDS):
        check.fail("EVIDENCE_SCOPE_MISMATCH", "scope")
    if evidence.get("identityVerified") is not True:
        check.fail("EVIDENCE_SCOPE_MISMATCH", "identity")
    if evidence.get("availability") != "active":
        check.fail("CATALOG_UNAVAILABLE", "availability")
    if evidence.get("targetSupported") is not True or not action.get("targetHash") or action.get("horizon") not in ("near_term", "long_term"):
        check.fail("TARGET_UNSUPPORTED", "target")
    try:
        hash_matches = action.get("targetHash") == target_hash(action)
    except (ValueError, TypeError):
        hash_matches = False
    if not hash_matches:
        check.fail("TARGET_UNSUPPORTED", "targetHash")
    target = _mapping(action.get("target"))
    if intent == "crown_completion" and subtype != "ng_reduction" and (target.get("kind") != "crown" or target.get("crown") != subtype):
        check.fail("TARGET_UNSUPPORTED", "target.crown")
    if intent == "discovery" and target.get("kind") != "explore_chart":
        check.fail("TARGET_UNSUPPORTED", "target.kind")
    refs = evidence.get("evidenceRefs")
    if not isinstance(refs, list) or not refs or any(not isinstance(ref, str) or not ref for ref in refs):
        refs = []
        check.fail("EVIDENCE_MISSING", "evidenceRefs")
    known = _time(evidence.get("knownAt"))
    if not known:
        check.fail("EVIDENCE_MISSING", "knownAt")
    elif known > as_of:
        check.fail("EVIDENCE_FUTURE")
    if evidence.get("userExcluded") is True:
        check.fail("USER_EXCLUDED")
    readiness = "not_actionable"
    if not check.reasons:
        if intent == "score_improvement":
            readiness = _score(action, evidence, as_of, check, prediction_contract=prediction_contract)
        elif intent == "crown_completion":
            readiness = _crown(action, evidence, as_of, check)
        elif intent == "dimension_training":
            readiness = _dimension(action, evidence, as_of, check)
        elif intent == "discovery":
            readiness = _discovery(action, evidence, as_of, check)
        elif intent == "challenge":
            task = _mapping(evidence.get("task"))
            if not task.get("taskId") or not task.get("version") or not task.get("authorityRef") or not task.get("requirements"):
                check.fail("TASK_DEFINITION_MISSING", "task.definition")
            if "progress" not in task or not _time(task.get("progressKnownAt")):
                check.fail("TASK_PROGRESS_MISSING", "task.progress")
            check.fail("EVALUATOR_UNREGISTERED", "task.dedicatedEvaluator")
    interest = subtype == "interest_discovery" and intent == "discovery"
    limitations = list(LIMITATIONS.get(intent, ["EVALUATOR_UNREGISTERED"]))
    if interest:
        limitations.append("INTEREST_NOT_LEVEL_FIT")
        if not check.reasons:
            check.reasons.append("DISCOVERY_INTEREST_SUPPORTED")
        check.reasons.append("LEVEL_MATCH_NOT_ASSESSED")
    elif readiness != "not_actionable":
        if intent == "score_improvement":
            positive = "SCORE_STABLE_SUPPORTED" if readiness == "ready_now" else "SCORE_BOUNDED_STRETCH"
        elif intent == "crown_completion":
            positive = "CROWN_BOUNDED_STRETCH" if readiness == "reasonable_stretch" else {
                "clear": "CROWN_CLEAR_NEAR_EVIDENCE", "full_combo": "CROWN_FC_NEAR_EVIDENCE",
                "dondaful_combo": "CROWN_DF_NEAR_EVIDENCE", "ng_reduction": "CROWN_NG_NEAR_EVIDENCE"}[subtype]
        elif intent == "dimension_training":
            positive = "DIMENSION_EXPLICIT_FOCUS"
        else:
            positive = "DISCOVERY_LEVEL_MATCHED"
        check.reasons.append(positive)
    reliability = _mapping(evidence.get("estimate")).get("reliability")
    confidence = "high" if readiness == "ready_now" or (interest and check.reasons == ["DISCOVERY_INTEREST_SUPPORTED", "LEVEL_MATCH_NOT_ASSESSED"]) else "medium" if readiness == "reasonable_stretch" else "unknown" if check.missing else "low"
    return {
        "evaluatorId": f"b4-contract:{subtype}", "evaluatorVersion": "1", "policyVersion": POLICY_VERSION,
        "evaluationScope": "interest_relevance" if interest else "target_actionability",
        "evaluatedAt": as_of.isoformat(), "asOf": as_of.isoformat(), "targetHash": action.get("targetHash"),
        "readiness": readiness, "evidenceRefs": list(dict.fromkeys(refs)),
        "confidence": {"subject": "evidence_sufficiency", "level": confidence,
                       "basisRefs": list(dict.fromkeys(refs)), "sourceReliability":
                       {"value": reliability, "scale": "0..1", "modelVersion": prediction_contract[0]}
                       if _number(reliability) and 0 <= reliability <= 1 and not interest and intent in ("score_improvement", "dimension_training", "discovery") else None},
        "missingEvidence": check.missing, "limitations": limitations, "reasonCodes": check.reasons,
    }


def compose_priority(rows, limit=5):
    """Final visible A cards: ready first, family dedup, N <= 2R, empty allowed.

    Call for each actual page/subset after visibility filtering. Never take an
    arbitrary page of an already composed slate without calling again.
    """
    if type(limit) is not int or limit < 0:
        raise ValueError("limit must be a nonnegative integer")
    ready, stretch, families, songs = [], [], set(), set()
    eligible = []
    for row in rows:
        action = _mapping(row.get("action"))
        evaluation = _mapping(row.get("actionability"))
        try:
            hash_matches = action.get("targetHash") == target_hash(action)
        except (TypeError, ValueError):
            hash_matches = False
        if (action.get("horizon") != "near_term" or not isinstance(row.get("familyId"), str) or not row["familyId"]
                or not hash_matches
                or evaluation.get("policyVersion") != POLICY_VERSION
                or evaluation.get("evaluatorId") != f"b4-contract:{action.get('subtype')}"
                or SUBTYPES.get(action.get("subtype")) != action.get("intent", action.get("intentType"))
                or evaluation.get("targetHash") != action.get("targetHash") or not action.get("targetHash")
                or evaluation.get("evaluationScope") != "target_actionability"
                or evaluation.get("missingEvidence") != [] or not evaluation.get("evidenceRefs")
                or evaluation.get("readiness") not in ("ready_now", "reasonable_stretch")):
            continue
        eligible.append(row)
    for row in sorted(eligible, key=lambda row: row["actionability"]["readiness"] != "ready_now"):
        if row["familyId"] in families or (row.get('song_id') is not None and row['song_id'] in songs):
            continue
        families.add(row["familyId"])
        if row.get('song_id') is not None:
            songs.add(row['song_id'])
        (ready if row["actionability"]["readiness"] == "ready_now" else stretch).append(row)
    selected = ready[:limit]
    selected += stretch[:min(len(selected), max(0, limit - len(selected)))]
    return [dict(deepcopy(row), priorityGroup="A") for row in selected]
