"""Lossless score projection for the DA2 importer.

An observation belongs to a particular revision and logical filename. Chart
rows and scalar fields describe one *content* within one source. Only these
content rows can be reused across observations, never the observations.
"""

from collections import defaultdict
from datetime import datetime
import json
import math
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from .snapshot import Snapshot


_CHART = (
    "song_no",
    "level",
    "high_score",
    "good_cnt",
    "ok_cnt",
    "ng_cnt",
    "combo_cnt",
    "stage_cnt",
    "clear_cnt",
    "full_combo_cnt",
    "dondaful_combo_cnt",
    "pound_cnt",
    "best_score_rank",
)
# Low bits distinguish missing from SQL NULL; the extra bit retains numeric
# song IDs without treating string IDs like "001" as the same key.
_INTEGER_ID = 1 << len(_CHART)
_EXTRA = ("highscore_datetime", "update_datetime", "highscore_mode", "_hiroba_crown", "_hiroba_badge")
_OPTIONS = 1 << (len(_CHART) + 1 + len(_EXTRA))
_SHANGHAI = ZoneInfo("Asia/Shanghai")
COLUMNS = {
    "source": ("source_id", "kind", "current_present"),
    "raw_record": ("source_id", "digest", "byte_size", "original_bytes"),
    "material": ("source_id", "logical_name", "digest", "mtime_ns", "ctime_ns"),
    "commit_record": (
        "source_id",
        "commit_id",
        "sequence",
        "parent_id",
        "parent_state",
        "manifest_digest",
        "request_digest",
        "dependency_digest",
    ),
    "head": ("source_id", "commit_id", "sequence"),
    "observation": (
        "source_id",
        "revision",
        "ordinal",
        "logical_name",
        "digest",
        "mtime_ns",
        "ctime_ns",
        "full_state",
        "writer_source",
        "source_account",
        "time_basis",
        "observed_at",
    ),
    "chart_score": (
        "source_id",
        "digest",
        "ordinal",
        "operation",
        *_CHART,
        "field_mask",
        "highscore_datetime",
        "update_datetime",
        "highscore_mode",
        "hiroba_crown",
        "hiroba_badge",
        "option_0",
        "option_1",
        "option_2",
        "option_3",
    ),
    "field_value": (
        "source_id",
        "digest",
        "path",
        "kind",
        "text_value",
        "integer_value",
        "float_value",
        "boolean_value",
    ),
    "merge_input": ("source_id", "digest", "ordinal", "dependency_source"),
    "tombstone": ("source_id", "commit_id", "logical_name"),
    "source_gap": ("source_id", "issue", "reference", "detail"),
}


def _bigint(value):
    return type(value) is int and -(2**63) <= value < 2**63


def _pointer(path, key):
    return path + "/" + key.replace("~", "~0").replace("/", "~1")


def _fields(value, path):
    """SQL scalar tree with explicit null, empty containers and array positions."""
    text = integer = number = flag = None
    if isinstance(value, dict):
        kind = "object"
    elif isinstance(value, list):
        kind, integer = "array", len(value)
    elif value is None:
        kind = "null"
    elif isinstance(value, bool):
        kind, flag = "boolean", value
    elif _bigint(value):
        kind, integer = "integer", value
    elif isinstance(value, int):
        kind, text = "wide_integer", str(value)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("nonfinite scalar")
        kind, number = "float", value
    else:
        kind, text = "string", value
    yield path, kind, text, integer, number, flag
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _fields(v, _pointer(path, k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _fields(v, f"{path}/{i}")


def _chart(song):
    mask = 0
    values = []
    extra = dict(song)
    for bit, name in enumerate(_CHART):
        value = song.get(name)
        if name == "song_no" and type(value) is int:
            mask |= _INTEGER_ID
            value = str(value)
        valid = isinstance(value, str) if name == "song_no" else _bigint(value)
        if name in song and (value is None or valid):
            del extra[name]
            mask |= 1 << bit
            values.append(value)
        else:
            values.append(None)
    attrs = []
    for bit, name in enumerate(_EXTRA, len(_CHART) + 1):
        v = extra.get(name)
        if name in extra and (v is None or (_bigint(v) if name == "highscore_mode" else type(v) is str)):
            mask |= 1 << bit
            attrs.append(extra.pop(name))
        else:
            attrs.append(None)
    options = extra.get("option_flg")
    if isinstance(options, list) and len(options) == 4 and all(type(v) in (int, str, float) for v in options):
        mask |= _OPTIONS
        del extra["option_flg"]
        # Preserve the original numeric/string distinction in each option slot.
        attrs.extend(
            ("s" + v if isinstance(v, str) else "i" + str(v) if type(v) is int else "f" + repr(v))
            for v in options
        )
    else:
        attrs.extend((None,) * 4)
    return (*values, mask, *attrs), extra


def _project(doc, prefix, rows, gaps):
    _, digest = prefix
    fields = rows["field_value"]

    def keep(path, item):
        fields.extend((*prefix, *field) for field in _fields(item, path))

    if not isinstance(doc, dict):
        gaps.add(("invalid_document", digest, None))
        keep("", doc)
        return
    keep("", {})
    if not isinstance(doc.get("songs"), list):
        gaps.add(("nonstandard_songs", digest, None))
    offset = len(doc["songs"]) if isinstance(doc.get("songs"), list) else 0
    for key, value in doc.items():
        path = _pointer("", key)
        if key not in ("songs", "songs_removed") or not isinstance(value, list):
            keep(path, value)
            continue
        fields.append((*prefix, path, "array", None, len(value), None, None))
        remove = key == "songs_removed"
        for i, item in enumerate(value):
            location = f"{path}/{i}"
            if remove and isinstance(item, list) and len(item) == 2:
                song = dict(zip(_CHART[:2], item))
            elif not remove and isinstance(item, dict):
                song = item
            else:
                gaps.add(("invalid_chart_shape", digest + location, None))
                keep(location, item)
                continue
            values, extra = _chart(song)
            if values[0] is None or values[1] is None:
                gaps.add(("invalid_chart_key", digest + location, None))
            if remove and extra:
                keep(location, item)
                continue
            rows["chart_score"].append(
                (*prefix, offset + i if remove else i, "remove" if remove else "upsert", *values)
            )
            for name, field in extra.items():
                keep(_pointer(location, name), field)
                if name in _CHART:
                    gaps.add(("nonstandard_counter", digest + location + "/" + name, None))


def _metadata(doc, prefix, rows, gaps):
    from taiko_store.score_baseline import _observation_time

    sid, digest = prefix
    if not isinstance(doc, dict):
        return "unknown", None, None, None
    meta = doc.get("_meta") or {}
    if not isinstance(meta, dict):
        gaps.add(("invalid_metadata", digest, None))
        return "unknown", None, None, None
    if type(meta.get("full")) is bool:
        state = "full" if meta["full"] else "delta"
    elif not meta and {"songs", "profile", "achievement"} <= doc.keys():
        state = "implicit_full"
    else:
        state = "unknown"
    stamp, basis = _observation_time(meta, 0)
    observed = None if basis == "file-mtime" else stamp.isoformat(timespec="microseconds")
    members = meta.get("merge_topology") or meta.get("mergeTopology") or meta.get("member_ids") or []
    if isinstance(members, list):
        seen = set()
        for i, member in enumerate(members):
            if type(member) not in (str, int) or not str(member):
                gaps.add(("invalid_member", f"{digest}/{i}", None))
                continue
            if str(member) in seen or str(member) == sid:
                gaps.add(("invalid_merge", f"{digest}/{i}", None))
            seen.add(str(member))
            rows["merge_input"].append((*prefix, i, str(member)))
    else:
        gaps.add(("invalid_topology", digest, None))
    source = meta.get("source")
    account = meta.get("source_account", meta.get("sourceAccount"))
    return (
        state,
        source if isinstance(source, str) else None,
        str(account) if type(account) in (str, int) else None,
        observed,
    )


def _ordered(snap, cid):
    from taiko_bot.history_adapter import snapshot_name_time

    events = []
    for name, material in snap.view(cid).items():
        mt, ct = snap.times(cid, name)
        if name == "current":
            yield 0, name, material, mt, ct, "current"
        else:
            stamp = snapshot_name_time(name)
            basis = "filename" if stamp else "mtime"
            when = stamp or datetime.fromtimestamp(mt / 1e9, _SHANGHAI).replace(tzinfo=None)
            events.append((when, name, material, mt, ct, basis))
    for ordinal, (_, *event) in enumerate(sorted(events), start=1):
        yield ordinal, *event


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON keys")
    return result


def _finite(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("nonfinite scalar")
    return value


def _decode(raw, prefix, rows, gaps):
    # Never accept the last of duplicate keys as a fact. Unparseable material
    # stays available in raw_record for export and manual reconciliation.
    try:
        doc = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_finite, parse_float=_finite)
    except (ValueError, RecursionError):
        gaps.add(("invalid_document", prefix[1], None))
        return "unknown", None, None, None
    _project(doc, prefix, rows, gaps)
    return _metadata(doc, prefix, rows, gaps)


def score_rows(snap: "Snapshot") -> dict[str, list[tuple]]:
    sid = snap.sid
    rows = {table: [] for table in COLUMNS}
    gaps = set(snap.gaps)
    active = snap.view(snap.head)
    kind = (
        "managed" if snap.head else "legacy" if "current" in active else "history_only" if active else "empty"
    )
    rows["source"].append((sid, kind, "current" in active))
    raw = set()
    for name, f in sorted(snap.files.items()):
        if f.digest not in raw:
            rows["raw_record"].append((sid, f.digest, len(f.raw), f.raw))
            raw.add(f.digest)
        rows["material"].append((sid, name, f.digest, f.mtime, f.ctime))
    revisions = sorted(snap.commits, key=lambda cid: (snap.commits[cid]["sequence"], cid))
    for cid in revisions:
        doc = snap.commits[cid]
        parent = doc.get("previousCommitId")
        state = "origin" if parent is None else "known" if parent in snap.commits else "missing"
        rows["commit_record"].append(
            (
                sid,
                cid,
                doc["sequence"],
                parent,
                state,
                snap.files[f"commits/{cid}.json"].digest,
                doc.get("requestHash"),
                doc.get("dependencyHash"),
            )
        )
    if snap.head:
        rows["head"].append((sid, snap.head, snap.commits[snap.head]["sequence"]))
    else:
        revisions.append(None)
    rows["tombstone"].extend((sid, cid, key) for cid, key in sorted(snap.tombstones))
    metadata = {}
    for cid in revisions:
        revision = cid or "legacy"
        has_base = False
        for ordinal, name, f, mt, ct, basis in _ordered(snap, cid):
            if f.digest not in metadata:
                metadata[f.digest] = _decode(f.raw, (sid, f.digest), rows, gaps)
            state, writer, account, observed = metadata[f.digest]
            if ordinal:
                # A current score never supplies a missing historical baseline.
                if state in ("full", "implicit_full"):
                    has_base = True
                elif not has_base:
                    gaps.add(("before_baseline", f"{revision}/{ordinal}", f.digest))
                if state == "unknown":
                    gaps.add(("unknown_history_kind", f.digest, None))
            rows["observation"].append(
                (sid, revision, ordinal, name, f.digest, mt, ct, state, writer, account, basis, observed)
            )
    rows["source_gap"].extend((sid, *item) for item in sorted(gaps))
    return rows


def _scalar(kind, text, integer, number, flag):
    if kind == "object":
        return {}
    if kind == "array":
        return [None] * integer
    if kind == "wide_integer":
        return int(text)
    return {"string": text, "integer": integer, "float": number, "boolean": flag, "null": None}[kind]


def restore_document(chart_rows, field_rows):
    """Reconstruct one digest from relational rows without consulting raw_record."""
    nodes = defaultdict(list)
    domains = set()
    for sid, digest, path, *scalar in field_rows:
        domains.add((sid, digest))
        nodes[path.count("/")].append((path, _scalar(*scalar)))
    if len(domains) != 1 or len(nodes[0]) != 1:
        raise ValueError("expected one score document")
    root = nodes[0][0][1]
    if isinstance(root, dict):
        for path, item in nodes[1]:
            root[path[1:].replace("~1", "/").replace("~0", "~")] = item
    for sid, digest, pos, op, *values in chart_rows:
        if (sid, digest) not in domains:
            raise ValueError("chart from different document")
        mask = values[len(_CHART)]
        if mask & _INTEGER_ID:
            values[0] = int(values[0])
        if op == "remove":
            offset = len(root["songs"]) if isinstance(root.get("songs"), list) else 0
            if pos < offset:
                raise ValueError("invalid removal ordinal")
            root["songs_removed"][pos - offset] = values[:2]
        elif op == "upsert":
            root["songs"][pos] = {
                name: values[index] for index, name in enumerate(_CHART) if mask & (1 << index)
            }
            song = root["songs"][pos]
            for bit, name in enumerate(_EXTRA, len(_CHART) + 1):
                if mask & (1 << bit):
                    song[name] = values[bit]
            if mask & _OPTIONS:
                song["option_flg"] = [{"s": str, "i": int, "f": float}[v[0]](v[1:]) for v in values[-4:]]
        else:
            raise ValueError("unknown chart operation")
    # Insert nested fields after the standard chart records. Depth ordering
    # ensures each container exists even if COPY/read order changes.
    for depth in sorted(nodes):
        if depth == 0 or (depth == 1 and isinstance(root, dict)):
            continue
        for path, item in nodes[depth]:
            parts = [part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/")]
            node = root
            for key in parts[:-1]:
                node = node[int(key)] if isinstance(node, list) else node[key]
            node[int(parts[-1]) if isinstance(node, list) else parts[-1]] = item
    return root
