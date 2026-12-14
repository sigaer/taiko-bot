"""Additional public download datasets, bound to the matching immutable song catalog in QA."""

import hashlib
import json
from pathlib import Path

from wave3 import require

PUBLIC = (
    "region_map",
    "music_donda_list",
    "song_difficulty",
    "grade_dojo_nijiiro_2025_simple",
    "grade_dojo_nijiiro_history_simple",
    "analyze_result_filtered",
    "tja_note_counts",
    "city",
    "twso_data",
    "branch_audio_manifest",
)


def prepare_public(cur, run, apply):
    # Same files as the public manifest plus the branch-audio index. No arbitrary paths.
    base = Path("/home/sigaer/taiko")
    cur.execute("SELECT name,digest FROM catalog.dataset WHERE run_id=%s", (run,))
    existing = dict(cur)
    require(
        existing.get("song_data.json")
        == hashlib.sha256((base / "songs/song_data.json").read_bytes()).hexdigest()
    )
    expected = {
        "song_data.json",
        "song_data_raw.json",
        "song_alias.json",
        "song_score.json",
        "taiko_goku_onis.json",
        "taiko_goku_all_levels_stream.json",
        "constants_id_v2.csv",
        "progress-options-v1",
        "rating_structured_with_ids.json",
    }
    require(not set(existing) - expected - {n + ".json" for n in PUBLIC})
    for n in PUBLIC:
        name = n + ".json"
        path = (base if n == "city" else base / "songs") / name
        require(
            path.resolve(strict=True) == path and path.is_file() and path.stat().st_size < 64 * 1024 * 1024
        )
        data = path.read_bytes()
        checksum = hashlib.sha256(data).hexdigest()
        require(isinstance(json.loads(data), (list, dict)) and path.read_bytes() == data)
        require(existing.get(name, checksum) == checksum)
        if apply and name not in existing:
            cur.execute(
                """INSERT INTO catalog.dataset(run_id,name,digest,byte_size,row_count,original_bytes)
                    VALUES(%s,%s,%s,%s,1,%s)""",
                (run, name, checksum, len(data), data),
            )
            cur.execute(
                """INSERT INTO catalog.item(run_id,name,ordinal,attributes)
                    VALUES(%s,%s,0,%s::jsonb)""",
                (run, name, data.decode("utf-8-sig")),
            )
        print("public", name, checksum)
    if not apply:
        return
    cur.execute("SELECT relrowsecurity FROM pg_class WHERE oid='catalog.dataset'::regclass")
    require(cur.fetchone() == (True,))
    cur.execute("GRANT SELECT(original_bytes) ON catalog.dataset TO da2_catalog_app")
    cur.execute(
        """INSERT INTO community.forum_threads
      (run_id,partition_key,id,section_id,author_user_id,thread_type,title,summary,content_blocks_json,
       tags_json,status,is_featured,is_pinned,is_locked,view_count,like_count,reply_count,latest_post_at,created_at,updated_at)
      VALUES(%s,'runtime',55001,55001,55001,'discussion','Wave5 chart','Wave5',
       '[{"type":"paragraph","text":"Private browser gate"}]','[]','published',false,0,0,0,0,0,now(),now(),now())
      ON CONFLICT DO NOTHING""",
        (run,),
    )
    cur.execute(
        """INSERT INTO ugc.ugc_charts(run_id,partition_key,chart_id,song_id,difficulty_code,source_key,catalog_revision,status)
         SELECT run_id,'runtime',55001,1156,4,'wave5/1156/4',revision,'active' FROM catalog.release WHERE run_id=%s
         ON CONFLICT DO NOTHING""",
        (run,),
    )


def readiness(live):
    """Check immutable release material even after the QA database is retired."""
    from wave3 import RUN as live_run, HERE
    import re

    pins = (HERE / "wave5_catalog.sha256").read_text().splitlines()
    approved = {}
    for line in pins:
        value, name = line.split("  ")
        require(re.fullmatch("[0-9a-f]{64}", value) and name not in approved)
        approved[name] = value
    require(len(approved) == 19)
    supplementary = {n + ".json" for n in PUBLIC} | {"progress-options-v1"}
    require(supplementary <= approved.keys())
    with live, live.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute(
            """SELECT name,CASE WHEN length(original_bytes)=byte_size AND
          encode(sha256(original_bytes),'hex')=digest THEN digest END
          FROM catalog.dataset WHERE run_id=%s""",
            (live_run,),
        )
        actual = dict(cur)
        require(actual and not actual.keys() - approved.keys())
        require(all(approved[n] == digest for n, digest in actual.items()))
        print("live matching catalog entries", len(actual))
        for name in sorted(approved.keys() - actual.keys()):
            require(name in supplementary)
            print("missing", name, approved[name])
        cur.execute("""SELECT has_column_privilege('da2_community_app','community.web_support_tickets','content','SELECT'),
          has_column_privilege('da2_community_app','community.web_support_ticket_messages','author_role','SELECT'),
          has_column_privilege('da2_catalog_app','catalog.dataset','original_bytes','SELECT')""")
        access = cur.fetchone()
        print("live support list, message metadata, catalog bytes", *access)
        if actual != approved or not all(access):
            print("HOLD missing catalog objects or column privileges")
            raise SystemExit(2)
