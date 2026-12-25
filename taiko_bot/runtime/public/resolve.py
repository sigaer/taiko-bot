def resolve_query(raw_q: str, stripped_q: str, query_with_mode):
    """Keep the winning match mode so an explicit ID never changes versions."""
    if not stripped_q or stripped_q == raw_q:
        return query_with_mode(raw_q)

    # 先保留真正存在的“里xxx/鬼xxx”精确别名或曲名，再优先解析去前缀后的关键词。
    for query, options in (
        (raw_q, dict(allow_partial=False, allow_fuzzy=False)),
        (stripped_q, dict(allow_fuzzy=False)),
        (raw_q, dict(allow_fuzzy=False)),
        (stripped_q, {}),
    ):
        rows, mode = query_with_mode(query, **options)
        if rows:
            return rows, mode
    return query_with_mode(raw_q)
