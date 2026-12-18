"""DB-backed song alias management for bot commands."""

from da2 import catalog_store, runtime
from da2.slim import catalog as slim_catalog


def add_song_alias(song_id, alias, title, actor, nickname="", group_id=None, group_name=None):
    alias = str(alias or "").strip()
    if not alias or not str(actor or "").strip():
        raise ValueError("invalid alias request")
    with runtime.session("catalog") as cur:
        # Serialize concurrent alias edits on the shared dataset row.
        cur.execute("SELECT 1 FROM da2_catalog.shared_dataset WHERE name='song_alias.json' FOR UPDATE")
        rows = catalog_store.read_shared_value(cur, "song_alias.json")
        if not isinstance(rows, list):
            raise ValueError("song_alias must be an array")
        target = None
        for entry in rows:
            if isinstance(entry, dict) and str(entry.get("id")) == str(song_id):
                target = entry
                break
        if target is None:
            target = {"id": int(song_id), "aliases": [], "song_name_jp": title or ""}
            rows.append(target)
        aliases = target.get("aliases") or []
        if not isinstance(aliases, list):
            raise ValueError("invalid alias list")
        base = (target.get("song_name_jp") or title or "").lower()
        if alias.lower() == base or alias.lower() in {str(value).lower() for value in aliases}:
            return False
        target["aliases"] = [*aliases, alias]
        catalog_store.write_song_alias(cur, rows)
        catalog_store.append_alias_action(cur, {
            "action": "add_alias",
            "user_id": str(actor),
            "user_nickname": nickname,
            "group_id": None if group_id is None else str(group_id),
            "group_name": group_name,
            "song_id": str(song_id),
            "song_title": title,
            "alias": alias,
        })
        core_revision = slim_catalog.core_revision(cur)
        cur.execute("SELECT catalog.refresh_growth_model_slim(%s)", (core_revision,))
    return True
