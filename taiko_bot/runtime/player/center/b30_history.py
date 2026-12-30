"""Host preparation under the captured publication lease; no renderer I/O."""
from __future__ import annotations
import datetime
from pathlib import Path
from typing import *
from taiko_store import PublicationError
from .b30_support.score_calculator import *
from .b30_support.score_calculator import _compute_results_from_userdata_records
from .b30_support import taikob_v2 as v2
from .snapshot_history import parse_snapshot_time
from .history_time import (
    admit_history_snapshot, admit_history_songs, admit_history_time, history_time_ceiling,
    is_future_history_time, local_history_time,
)
from taiko_application.score.cancellation import check_cancelled
from ...request_timing import measured, phase
TrendPoint = Tuple[datetime.datetime, Dict[str,float], float]
TrendImageStatus = str
def _song_key(song: Dict[str, Any]) -> tuple:
    return (song.get("song_no"), song.get("level"))

def _history_snapshot_inputs(view, *, batch=False):
    ceiling = history_time_ceiling()
    timed = [(parse_snapshot_time(Path(name), fallback_mtime=lambda name=name: view.file_times("history/" + name)["mtime"]), name)
             for name in view.history_names()]
    admitted = [(ts, name) for ts, name in sorted(timed) if not is_future_history_time(ts, ceiling)]
    documents = None
    if batch and view.manifest and view.store.repository is not None and not view.recovered:
        documents = view.history_documents(name for _, name in admitted)
    for timestamp, name in admitted:
        try:
            snapshot = view.normalize(next(documents)) if documents is not None else view.decoded("history/" + name)
        except (OSError, UnicodeError):
            if view.manifest is not None:
                raise PublicationError("Canonical history is unavailable") from None
            continue
        except ValueError:
            # Invalid historical JSON remains excluded as in the old rebuild.
            continue
        snapshot = admit_history_snapshot(timestamp, snapshot, ceiling)
        if snapshot is not None:
            yield timestamp, snapshot

@measured("history.reconstruct")
def _reconstruct_user_snapshots(inputs, *, max_days=None):
    inputs = list(inputs)
    cutoff = inputs[-1][0].date() - datetime.timedelta(days=max_days-1) if inputs and max_days else None
    snapshots: List[Tuple[datetime.datetime, Dict[str, Any]]] = []
    current_profile: Dict[str, Any] = {}
    current_achievement: Dict[str, Any] = {}
    song_map: Dict[tuple, Dict[str, Any]] = {}
    has_base = False

    for dt, snapshot in inputs:
        check_cancelled()
        meta = snapshot.get("_meta", {}) if isinstance(snapshot, dict) else {}
        is_full = bool(meta.get("full")) or (
            isinstance(snapshot, dict)
            and "songs" in snapshot
            and "profile" in snapshot
            and "achievement" in snapshot
            and not meta
        )

        if is_full:
            current_profile = snapshot.get("profile", {}) if isinstance(snapshot, dict) else {}
            current_achievement = snapshot.get("achievement", {}) if isinstance(snapshot, dict) else {}
            songs = snapshot.get("songs", []) if isinstance(snapshot, dict) else []
            song_map = {_song_key(s): s for s in songs}
            has_base = True
        else:
            if not has_base:
                continue
            if "profile" in snapshot:
                current_profile = snapshot.get("profile") or {}
            if "achievement" in snapshot:
                current_achievement = snapshot.get("achievement") or {}
            for s in snapshot.get("songs", []) or []:
                song_map[_song_key(s)] = s
            for key in snapshot.get("songs_removed", []) or []:
                song_map.pop(tuple(key), None)

        if cutoff is not None and dt.date() < cutoff:
            continue
        snapshots.append(
            (
                dt,
                {
                    "_meta": meta,
                    "profile": current_profile,
                    "achievement": current_achievement,
                    "songs": list(song_map.values()),
                },
            )
        )

    return snapshots

def _limit_trend_points_to_recent_days(
    points: List[TrendPoint], max_days: Optional[int]
) -> List[TrendPoint]:
    ceiling = history_time_ceiling()
    points = [point for point in points if not is_future_history_time(point[0], ceiling)]
    if not points or not max_days:
        return points

    latest_date = points[-1][0].date()
    cutoff_date = latest_date - datetime.timedelta(days=max_days - 1)
    return [point for point in points if point[0].date() >= cutoff_date]

def _archived_rating_points(days):
    # A stored update without rated charts has no numerical trend point.
    return [(datetime.datetime.fromisoformat(row["capturedAt"]).replace(tzinfo=None),
             row["dimensions"], row["rating"]) for row in days.values() if row.get("sampleCount") != 0]


def _newer_kinoko_observation(snapshot, captured, archived):
    """Only the selected observation can supersede a frozen day in the plot."""
    meta = snapshot.get("_meta") or {}
    imported = (meta.get("imported_via") == "kinoko-history"
                or meta.get("source") in ("kinoko-import", "kinoko-history-current"))
    return imported and local_history_time(captured) > local_history_time(archived["capturedAt"])


@measured("history.rating_points")
def _build_daily_rating_points_from_view(
    user_id: int,
    N: int = 20,
    json_path: str | Path = "./songs/rating_structured_with_ids.json",
    max_days: Optional[int] = 30,
    *,
    collapse_duplicate_versions: bool = False,
    archive_namespace: Optional[str] = None,
    aggregate_topn_value_fn: Optional[
        Callable[[List[RatingResult], str, int], float]
    ] = None,
    compute_dim_topn_means_fn: Optional[
        Callable[[List[RatingResult], int], Dict[str, float]]
    ] = None,
    results_from_records_fn: Optional[
        Callable[[List[Dict[str, Any]]], List[Any]]
    ] = None,
    _publication_store, snapshots, persist_measurements: bool = True,
) -> Tuple[TrendImageStatus, List[TrendPoint]]:
    from .b30_daily import archive, archive_path, needs_measurement, store_measurement
    ceiling = history_time_ceiling()
    # Record-level admission never drops a snapshot, so it waits until the days
    # of the window are chosen: a long history is a million records to parse.
    snapshots = [(captured, payload) for captured, payload in snapshots
                 if admit_history_time(captured, payload, ceiling)]
    custom = any((aggregate_topn_value_fn, compute_dim_topn_means_fn, results_from_records_fn))
    namespace = archive_namespace or (None if custom else f"v1-top{N}" + ("-merged" if collapse_duplicate_versions else ""))
    if not snapshots:
        if namespace and (_publication_store.repository is not None or
                          archive_path(user_id, namespace, userdata_dir=_publication_store.root).exists()):
            with archive(user_id, namespace, userdata_dir=_publication_store.root, publication_store=_publication_store, writable=False) as days:
                if days:
                    frozen = _limit_trend_points_to_recent_days(sorted(_archived_rating_points(days)), max_days)
                    return ("ok", frozen) if frozen else ("no_rating_data", [])
        return "no_snapshot", []

    latest_snapshot_date = snapshots[-1][0].date()
    cutoff_date = (
        latest_snapshot_date - datetime.timedelta(days=max_days - 1)
        if max_days
        else None
    )
    snapshots_by_date: Dict[datetime.date, Tuple[datetime.datetime, Dict[str, Any]]] = {}
    for dt, snapshot in snapshots:
        if cutoff_date is not None and dt.date() < cutoff_date:
            continue
        snapshots_by_date[dt.date()] = (dt, snapshot)
    snapshots = [(dt, admit_history_songs(snapshot, ceiling)) for dt, snapshot in snapshots_by_date.values()]

    aggregate_topn_value_fn = aggregate_topn_value_fn or aggregate_topN_value
    compute_dim_topn_means_fn = compute_dim_topn_means_fn or compute_dim_topN_means
    # Reading an archived value does not depend on today's algorithm inputs.
    cfg = const_table = None
    def default_results(records):
        nonlocal cfg, const_table
        if cfg is None:
            cfg = load_rating_config(json_path)
            const_table = build_const_table(cfg["const_table"]["const_to_score"])
        return _compute_results_from_userdata_records(records, cfg, const_table,
            collapse_duplicate_versions=collapse_duplicate_versions)
    results_from_records_fn = results_from_records_fn or default_results

    from contextlib import nullcontext
    manager = archive(user_id, namespace, userdata_dir=_publication_store.root,
                      publication_store=_publication_store, writable=persist_measurements) if namespace else nullcontext({})
    with manager as stored:
        # Web computations may fill missing days locally, never update the shared archive.
        days = stored if persist_measurements else dict(stored)
        # Backfilled observations may be later than a frozen measurement.
        # Show them only for this query, preserving the archive and BXX baseline.
        backfilled = {}
        for captured, snapshot in snapshots:
            check_cancelled()
            day = captured.date().isoformat()
            target = days
            if not needs_measurement(days, captured):
                if not _newer_kinoko_observation(snapshot, captured, days[day]):
                    continue
                target = backfilled
            records = snapshot.get("songs", [])
            if not records:
                continue
            results = results_from_records_fn(records)
            if not results:
                continue
            store_measurement(target, captured, compute_dim_topn_means_fn(results, N),
                              aggregate_topn_value_fn(results, "AI_rating", N), len(results),
                              origin="historical-snapshot")
        # Include persisted days after their source snapshots have expired.
        points = _archived_rating_points(days | backfilled)

    if not points:
        return "no_rating_data", []

    points.sort(key=lambda x: x[0])
    daily: Dict[datetime.date, TrendPoint] = {}
    for dt, dim_means, overall in points:
        daily[dt.date()] = (dt, dim_means, overall)

    daily_points = sorted(daily.values(), key=lambda x: x[0])
    return "ok", _limit_trend_points_to_recent_days(daily_points, max_days)

@measured("history.capture")
def capture(provider, view, store, command, current):
    """Capture only current score measurements. BXX never opens history."""
    from ..bxx_summary import comparison
    from .b30_daily import archive, SHANGHAI
    N, args, use_v2, dynamic, dim = command
    try:
        observed = str(datetime.datetime.fromtimestamp(round(view.file_times('current')['ctime'])))
    except FileNotFoundError:
        observed = None
    provider.b30_observed_at = observed
    provider.b30_inputs = dict(observed_at=observed, comparison={})
    from .b30_support.parsing import _parse_taikob_dim_arg
    v2_dim, unknown = _parse_taikob_dim_arg(args, v2.V2_TAIKOB_DIM_ALIASES)
    if use_v2 and not dynamic and not unknown and current is not None:
        from .taikob_v2_data import load_v2_snapshot
        provider.b30_snapshot = load_v2_snapshot()
    summary = (use_v2 and not dynamic and v2_dim is None and not unknown) or (not use_v2 and not args)
    if summary and current is not None:
        try:
            version = 'v2' if use_v2 else 'v1'
            with archive(store.identity, f'{version}-top20', userdata_dir=store.root,
                         publication_store=store, writable=False) as days:
                provider.b30_inputs['comparison'] = comparison(days, records=current.get('songs', []),
                    version=version, count=N, captured=datetime.datetime.now(SHANGHAI).isoformat(),
                    context=getattr(provider, 'b30_context', None),
                    source_ref=view.manifest.get('files', {}).get('current', {}).get('sha256') if view.manifest else None,
                    # The same reference daily_ability records at update time.
                    snapshot_ref=view.manifest.get('lastSnapshotKey') if view.manifest else None)
        except (TypeError, ValueError, KeyError, IndexError, AttributeError, PublicationError, OSError):
            # A missing/incompatible derived summary never triggers historical
            # repair or fabricates a NEW/delta. The next update replaces it.
            provider.b30_inputs['comparison'] = {}
    return ()
