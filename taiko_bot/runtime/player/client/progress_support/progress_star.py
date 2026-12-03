from __future__ import annotations


from sakura_taiko_core.score import progress as _progress

from .progress_catalog import load_star_progress_chart_keys

StarProgressSummary = _progress.StarProgressSummary

def build_star_progress_summary(progress_items, best_map):
    return _progress.build_star_progress_summary(progress_items, best_map,
        available_chart_keys=load_star_progress_chart_keys())
