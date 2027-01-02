"""The v2 score writer's canonical content fingerprint, before SQL projection."""
from hashlib import sha256

import ujson


def score_content_hash(document: dict) -> str:
    meta = dict(document.get("_meta") or {})
    meta.pop("content_sha256", None)
    body = ujson.dumps({**document, "_meta": meta}, ensure_ascii=False, sort_keys=True)
    return sha256(body.encode("utf-8")).hexdigest()
