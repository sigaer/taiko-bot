"""Typed Viewer promotion. Readback covers the source and the transformed rows."""

from collections import Counter
from hashlib import sha256
from types import SimpleNamespace

from da2.db import DOMAINS, transaction
from da2.engine import fingerprint
from da2.ops import hiroba_vault as vault
from da2.runtime import activate
from da2_identity.core_delta import GROUPS
from da2_identity.delta import EXTENSIONS, SOURCE
from da2_identity import native_delta as native
from wave3 import RUN, require


def plans(conn):
    result = []
    with conn, conn.cursor() as cur:
        for d in DOMAINS:
            cur.execute(f"""SELECT run_id,partition_key,expected_count,expected_hash,source_system
                FROM {d}.partition p JOIN {d}.migration_run USING(run_id)
                WHERE source_system IN ('viewer-extension','viewer-core','viewer-native','viewer-vault')
                AND status='verified' AND imported_count=expected_count AND expected_hash=actual_hash
                AND difference_count=0 AND NOT EXISTS (SELECT FROM {d}.difference r WHERE
                (r.run_id,r.partition_key)=(p.run_id,p.partition_key)) ORDER BY partition_key""")
            for source, key, n, h, system in cur:
                require(source != RUN)
                t = key.split("/")[1]
                if system == "viewer-vault":
                    require(key == vault.KEY and d == "principal")
                    t = vault.TABLE
                elif system == "viewer-core":
                    require(t in GROUPS[d] and key.startswith("core/"))
                elif system == "viewer-extension":
                    require(t in EXTENSIONS and key.startswith("viewer/"))
                else:
                    require(t in native.TABLES[d] and key == "native/" + t)
                require(SOURCE[t]["domain"] == d)
                result.append((d, t, source, key, (n, h), system))
    require(len(result) == 250 and {p[1] for p in result} == SOURCE.keys())
    require(sum(p[4][0] for p in result) == 113522 + 20949)
    order = [t for group in (*GROUPS.values(), *native.TABLES.values()) for t in group]
    return sorted(result, key=lambda p: order.index(p[1]) if p[1] in order else len(order))


def exclusions(conn):
    with conn, conn.cursor() as cur:
        cur.execute(
            """SELECT id FROM identity.web_taiko_bindings WHERE source='wahlap'
              AND taiko_id !~ '^[0-9]{1,25}$' AND run_id<>%s""",
            (RUN,),
        )
        bindings = {r[0] for r in cur}
        cur.execute(
            """SELECT id,user_id FROM annual.web_beta_participants p
           WHERE run_id<>%s AND user_id IS NOT NULL AND NOT EXISTS
            (SELECT FROM identity.web_user_accounts u WHERE u.id=p.user_id AND u.run_id<>%s)""",
            (RUN, RUN),
        )
        members = dict(cur)
        cur.execute(
            """SELECT id FROM annual.web_annual_summaries WHERE binding_id=ANY(%s)
                        AND run_id<>%s""",
            (list(bindings), RUN),
        )
        summaries = {r[0] for r in cur}
    require(len(bindings) == 6 and len(members) == 3)
    return bindings, members, summaries


def keep(t, row, excluded):
    bindings, members, summaries = excluded
    if t.startswith("web_annual_") and row.get("summary_id") in summaries:
        return False
    if t == "web_taiko_bindings":
        return row["id"] not in bindings
    if t == "web_beta_participants":
        return row["id"] not in members
    if t.startswith("web_beta_"):
        return row.get("participant_id") not in members and row.get("user_id") not in members.values()
    if t not in ("web_taiko_binding_revocations", "web_developer_resource_grant_events"):
        return row.get("binding_id") not in bindings
    return True


def page(cur, d, t, run, key, system):
    rows = {}
    fields = {}
    for name in [t, "document_node"] if system == "viewer-core" else [t]:
        cur.execute(f"SELECT * FROM {d}.{name} WHERE run_id=%s AND partition_key=%s", (run, key))
        fields[name] = [c.name for c in cur.description][2:]
        rows[name] = [r[2:] for r in cur]
    return fields, rows


def copy_page(cur, d, t, source, key, expected, system, excluded, apply):
    fields, rows = page(cur, d, t, source, key, system)
    require(fingerprint(rows) == expected)
    rows[t] = [r for r in rows[t] if keep(t, dict(zip(fields[t], r, strict=True)), excluded)]
    projected = fingerprint(rows)
    if apply:
        cur.execute(
            f"""INSERT INTO {d}.partition(run_id,partition_key,expected_count,expected_hash,status)
             VALUES (%s,%s,%s,%s,'loading') ON CONFLICT DO NOTHING""",
            (RUN, key, *projected),
        )
        if cur.rowcount:
            from da2.engine import copy_rows

            for name, data in rows.items():
                if data:
                    copy_rows(cur, d + "." + name, (RUN, key), data)
            cur.execute(
                f"""UPDATE {d}.partition SET status='verified',imported_count=expected_count,
               actual_hash=expected_hash WHERE run_id=%s AND partition_key=%s""",
                (RUN, key),
            )
        cur.execute(
            f"""SELECT imported_count,actual_hash,status FROM {d}.partition
                       WHERE run_id=%s AND partition_key=%s""",
            (RUN, key),
        )
        require(cur.fetchone() == (*projected, "verified"))
        require(fingerprint(page(cur, d, t, RUN, key, system)[1]) == projected)
    return projected


def copy_native(cur, d, t, source, key, expected, excluded, apply):
    columns = native.fields(cur, d, t)
    select = ",".join('"' + k + '"' + ("::text" if v == "jsonb" else "") for k, v in columns.items())
    cur.execute(f"SELECT {select} FROM {d}.{t} WHERE run_id=%s", (source,))
    rows = list(cur)
    require(native.checksum(t, columns, rows) == expected)
    data = []
    for row in rows:
        values = dict(zip(columns, row, strict=True))
        if keep(t, values, excluded):
            values["run_id"] = RUN
            data.append(tuple(values.values()))
    if apply:
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (RUN,))
        native.load(cur, SimpleNamespace(run=RUN, domain=d), t, columns, data)
    return native.checksum(t, columns, data)


def copy_vault(cur, source, expected, apply):
    data = vault.readback(cur, source)
    require(fingerprint({vault.TABLE: data}) == expected)
    if apply:
        cur.execute("SELECT set_config('taiko.run_id',%s,true)", (RUN,))
        cur.execute(
            """INSERT INTO principal.partition(run_id,partition_key,expected_count,expected_hash,status)
          VALUES (%s,%s,%s,%s,'loading') ON CONFLICT DO NOTHING""",
            (RUN, vault.KEY, *expected),
        )
        if cur.rowcount:
            for account, owner, ref, blob in data:
                cur.execute(
                    "INSERT INTO principal.hiroba_envelope VALUES (%s,%s,%s,%s)", (RUN, vault.KEY, ref, blob)
                )
                cur.execute(
                    """INSERT INTO principal.web_hiroba_credentials(taiko_no,configured_by_qq,run_id,secret_ref)
                           VALUES (%s,%s,%s,%s)""",
                    (account, owner, RUN, ref),
                )
            cur.execute(
                """UPDATE principal.partition SET status='verified',imported_count=expected_count,
               actual_hash=expected_hash WHERE run_id=%s AND partition_key=%s""",
                (RUN, vault.KEY),
            )
        require(fingerprint({vault.TABLE: vault.readback(cur, RUN)}) == expected)
    return expected


def run(conn, apply):
    jobs = plans(conn)
    excluded = exclusions(conn)
    held = Counter()
    root = sha256()
    if apply:
        for d in sorted({j[0] for j in jobs}):
            activate(conn, d, RUN)
    for d, t, source, key, expected, system in jobs:
        try:
            with transaction(conn, d, "loader") as cur:
                cur.execute("SELECT set_config('taiko.run_id',%s,true)", (source,))
                if system == "viewer-native":
                    actual = copy_native(cur, d, t, source, key, expected, excluded, apply)
                elif system == "viewer-vault":
                    actual = copy_vault(cur, source, expected, apply)
                else:
                    actual = copy_page(cur, d, t, source, key, expected, system, excluded, apply)
                if expected[0] != actual[0]:
                    held[t] += expected[0] - actual[0]
                root.update(repr((d, t, source, key, expected, RUN, actual)).encode())
        except Exception:
            print("stop", d, t, key)
            raise
    print("tables", len(SOURCE), "partitions", len(jobs), "held", dict(held), "root", root.hexdigest())
