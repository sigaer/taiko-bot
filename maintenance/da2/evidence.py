"""Validate independent source cuts and readback summaries. No production I/O."""
from datetime import datetime, timezone
import json

from policy import DOMAINS, is_hash, require, digest


def unique(items):
    result = {}
    for key, value in items:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def decode(data):
    return json.loads(data, object_pairs_hook=unique)


def instant(text):
    stamp = datetime.fromisoformat(text)
    require(stamp.tzinfo is not None, "timezone required")
    return stamp


def count(n):
    return type(n) is int and n >= 0


def check_marks(raw, window, frozen):
    doc = decode(raw)
    require(doc["window"] == window and set(doc["domains"]) == set(DOMAINS), "snapshot scope")
    now = datetime.now(timezone.utc)
    for domain, item in doc["domains"].items():
        require(frozen <= instant(item["started"]) <= instant(item["ended"]) <= now, domain + " time")
        for k in ("source_version", "cursor", "mapping_version"):
            require(isinstance(item[k], str) and item[k].strip(), domain + " " + k)
        for k in ("files_sha256", "db_sha256", "events_sha256", "isolation_sha256"):
            require(is_hash(item[k]), domain + " " + k)
        for k in ("inflight", "unknown", "quarantined", "rows"):
            require(count(item[k]), domain + " " + k)
        require(item["inflight"] == item["unknown"] == 0, domain + " unresolved")
    return doc["domains"]


def check_delta(raw, marks, marks_bytes, window):
    doc = decode(raw)
    require(doc["window"] == window and doc["snapshot_sha256"] == digest(marks_bytes),
            "delta watermark mismatch")
    require(set(doc["domains"]) == set(DOMAINS), "delta scope")
    for domain, item in doc["domains"].items():
        for key in ("inserted", "already_verified", "quarantined", "differences",
                    "unknown", "duplicate_effects", "dangling", "unverified_partitions"):
            require(count(item[key]), domain + " " + key)
        require(item["quarantined"] == marks[domain]["quarantined"] and
                item["inserted"] + item["already_verified"] + item["quarantined"] == marks[domain]["rows"],
                domain + " coverage")
        require(item["differences"] == item["unknown"] == item["duplicate_effects"]
                == item["dangling"] == item["unverified_partitions"] == 0, domain + " differences")
        require(is_hash(item["expected_sha256"]) and item["expected_sha256"] == item["readback_sha256"]
                and is_hash(item["partitions_sha256"]), domain + " readback")


def check_rollback(doc, window):
    require(doc["window"] == window and doc["unknown"] == 0 and doc["unmatched"] == 0
            and count(doc["pg_effects"]) and count(doc["reverse_verified"])
            and doc["pg_effects"] == doc["reverse_verified"], "unreconciled PostgreSQL writes")
    require(set(doc["domains"]) == set(DOMAINS), "rollback scope")
    for domain, pair in doc["domains"].items():
        require(is_hash(pair["expected"]) and pair["expected"] == pair["legacy"], domain + " parity")
