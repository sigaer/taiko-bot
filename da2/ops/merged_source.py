"""Use the same multi-binding merge rule under the PG store's member leases."""
from contextlib import ExitStack


def merged_source(args):
    from taiko_store.reader import score_read_view
    from taiko_store.merged_read import derive_merged_read, merge_rule_revision

    kind, raw, profile, *sources = args
    if (kind not in ("current", "history", "rating", "recommendations") or raw not in ("raw", "normal")
            or profile not in sources or not 2 <= len(sources) <= 128
            or len(set(sources)) != len(sources)
            or any(not s.isascii() or not s.isdecimal() or not 1 <= len(s) <= 25 for s in sources)):
        raise ValueError("Invalid source set")
    with ExitStack() as stack:
        views = {s: stack.enter_context(score_read_view("/nonexistent/da2", s)) for s in sorted(sources)}
        vector = [{"identity": s, **views[s].publication} for s in sources]
        analysis = kind in {"rating", "recommendations"}
        result = derive_merged_read(views, sources, profile, "current" if analysis else kind, raw_history=raw == "raw")
        if analysis:
            from .developer_analysis import analyze_songs
            result = {"current": result, "analysis": analyze_songs(result["songs"], kind)}
        return {"views": vector, "ruleRevision": merge_rule_revision(), "derived": result}
