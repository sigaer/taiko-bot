"""Change-point selection independent of the plotting backend."""
import datetime
from typing import Dict, Tuple

TrendPoint = Tuple[datetime.datetime, Dict[str, float], float]

PlayTrendPoint = Tuple[int, Dict[str, float], float]

def _trend_series_value(point: TrendPoint | PlayTrendPoint, series_name: str) -> float:
    if series_name == "综合Rating":
        return float(point[2])
    return float(point[1].get(series_name, 0.0))


def _is_same_trend_point(
    prev_point: TrendPoint | PlayTrendPoint,
    current_point: TrendPoint | PlayTrendPoint,
    displayed_series: list[str],
) -> bool:
    for series_name in displayed_series:
        if (
            abs(
                _trend_series_value(prev_point, series_name)
                - _trend_series_value(current_point, series_name)
            )
            > 1e-9
        ):
            return False
    return True


def _filter_unchanged_trend_points(
    points: list[TrendPoint] | list[PlayTrendPoint], displayed_series: list[str],
) -> list[TrendPoint] | list[PlayTrendPoint]:
    if len(points) <= 1:
        return points

    filtered = [points[0]]
    for idx in range(1, len(points)):
        current_point = points[idx]
        prev_raw_point = points[idx - 1]
        if _is_same_trend_point(prev_raw_point, current_point, displayed_series):
            continue
        filtered.append(current_point)
    return filtered
