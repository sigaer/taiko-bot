"""Isolated write/retry/concurrency/delete/permission and bridge self-test."""
from __future__ import annotations
import argparse, json, os, time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import psycopg2
from psycopg2 import errors
from da2.slim import catalog as slim_catalog, repository as slim, score as slim_score

METRICS = slim_score.METRICS


def connect(service):
    return psycopg2.connect(service=service, application_name="da2-slim-selftest", connect_timeout=10)


def chart_keys(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT song_id,course FROM da2_slim.chart WHERE side='single' ORDER BY song_id,course LIMIT 2")
        rows = cur.fetchall()
    if len(rows) != 2:
        raise ValueError("catalog lacks test charts")
    return rows


def document(source_id, charts, *, full=True, high=1000000):
    songs = []
    for index, (song_id, course) in enumerate(charts):
        songs.append({
            "song_no": song_id, "level": course, "high_score": high + index,
            "good_cnt": 10, "ok_cnt": 1, "ng_cnt": 0, "combo_cnt": 5,
            "pound_cnt": 2, "best_score_rank": 1, "stage_cnt": 1,
            "clear_cnt": 1, "full_combo_cnt": 0, "dondaful_combo_cnt": 0,
            "update_datetime": "2026-01-01 00:00:00", "option_flg": [1, 0, 0, "00"],
        })
    return {
        "_meta": {"full": full, "source": "wahlap", "source_account": source_id},
        "profile": {"userid": source_id, "mydon_name": "qa"},
        "achievement": {"count_level": 1}, "dojo": {}, "songs": songs,
    }


def cleanup(service, source):
    conn = connect(service)
    try:
        with conn, conn.cursor() as cur:
            slim.delete_source(cur, source)
    finally:
        conn.close()


def current(service, source):
    conn = connect(service)
    try:
        with conn, conn.cursor() as cur:
            return slim.current_document(cur, source), slim.manifest(cur, source)
    finally:
        conn.close()


def direct(service, charts):
    result = {}
    source = "qa-slim-direct-" + uuid4().hex[:8]
    conn = connect(service)
    try:
        with conn, conn.cursor() as cur:
            slim.ensure_source(cur, source, "real", "unknown")
        commit1 = uuid4().hex
        doc1 = document(source, charts, high=1111000)
        with conn, conn.cursor() as cur:
            m1 = slim.write_publication(cur, source, commit_id=commit1, sequence=1, current=doc1,
                                        current_snapshot_key=f"runtime:{commit1}:current")
        result["initial"] = {"files": sorted(m1["files"]), "sequence": m1["sequence"]}
        got, manifest = current(service, source)
        assert got and len(got["songs"]) == 2
        result["read_initial"] = {"songs": len(got["songs"]), "key": manifest["lastSnapshotKey"]}
        # exact retry returns the same state
        with conn, conn.cursor() as cur:
            m2 = slim.write_publication(cur, source, commit_id=commit1, sequence=1, current=doc1,
                                        current_snapshot_key=f"runtime:{commit1}:current")
        assert m2["commitId"] == m1["commitId"]
        result["retry_same"] = True
        # same key, different payload
        other = document(source, charts, high=9999999)
        try:
            with conn, conn.cursor() as cur:
                slim.write_publication(cur, source, commit_id=commit1, sequence=2, current=other,
                                       current_snapshot_key=f"runtime:{commit1}:current")
        except slim.SlimConflict:
            conn.rollback()
            result["retry_conflict"] = True
        else:
            raise AssertionError("same request key with different payload was accepted")
        # stale baseline
        try:
            with conn, conn.cursor() as cur:
                slim.write_publication(cur, source, commit_id=uuid4().hex, sequence=2, current=other,
                                       expected_base="stale-token")
        except slim.SlimConflict:
            conn.rollback()
            result["stale_baseline"] = True
        else:
            raise AssertionError("stale baseline was accepted")
        # delta changes only supplied fields and deletes one row
        with conn, conn.cursor() as cur:
            base = manifest["lastSnapshotKey"]
            d = slim.write_delta(cur, source, request_key="qa-delta-" + uuid4().hex,
                                 commit_id=uuid4().hex, sequence=2, expected_base=base,
                                 rows=[{"song_no": charts[0][0], "level": charts[0][1],
                                        "high_score": 1234567,
                                        "extra": {"update_datetime": "2026-02-02 00:00:00"}}],
                                 deletes=[(charts[1][0], charts[1][1], "single")])
            assert "current" in d["files"]
        got, _ = current(service, source)
        by_key = {(r["song_no"], r["level"]): r for r in got["songs"]}
        assert len(by_key) == 1 and by_key[(charts[0][0], charts[0][1])]["high_score"] == 1234567
        assert by_key[(charts[0][0], charts[0][1])]["update_datetime"] == "2026-02-02 00:00:00"
        result["delta"] = True
        # history-only observation and explicit removal
        hist_name = "history/data_qa_selftest.json"
        with conn, conn.cursor() as cur:
            m = slim.write_publication(cur, source, commit_id=uuid4().hex, sequence=3,
                                       current=slim.UNCHANGED,
                                       history={hist_name: {"_meta": {"full": True}, "songs": []}},
                                       active_history=[hist_name])
        assert hist_name in m["files"]
        with conn, conn.cursor() as cur:
            raw = slim.read_object(cur, source, m["files"][hist_name]["sha256"])
            assert json.loads(raw)["_meta"]["full"] is True
        with conn, conn.cursor() as cur:
            m = slim.write_publication(cur, source, commit_id=uuid4().hex, sequence=4,
                                       current=slim.UNCHANGED, history={hist_name: None},
                                       active_history=[])
        assert hist_name not in m["files"]
        result["history"] = True
        # delete current state; old retries cannot resurrect it
        with conn, conn.cursor() as cur:
            _, before = slim.manifest(cur, source), slim.current_reference(cur, source)
            base = before["last_snapshot_key"]
            m = slim.write_publication(cur, source, commit_id=uuid4().hex, sequence=3,
                                       current=None, expected_base=base)
        got, m = current(service, source)
        assert got is None and "current" not in m["files"]
        try:
            with conn, conn.cursor() as cur:
                slim.write_publication(cur, source, commit_id=uuid4().hex, sequence=4,
                                       current=doc1)
        except slim.SlimConflict:
            conn.rollback()
            result["delete_blocks_retry"] = True
        else:
            raise AssertionError("deleted source accepted a new current")
        result["delete"] = True
        result["direct_source"] = source
    finally:
        conn.close()
        cleanup(service, source)
    return result


def concurrency(service, charts):
    result = {}
    source = "qa-slim-concurrent-" + uuid4().hex[:8]
    conn = connect(service)
    try:
        with conn, conn.cursor() as cur:
            slim.ensure_source(cur, source, "real", "unknown")
        doc = document(source, charts)
        with conn, conn.cursor() as cur:
            base_manifest = slim.write_publication(cur, source, commit_id=uuid4().hex, sequence=1,
                                                   current=doc)
        base = base_manifest["lastSnapshotKey"]
        a = connect(service); b = connect(service)
        try:
            with a, a.cursor() as ca:
                a_manifest = slim.write_publication(ca, source, commit_id=uuid4().hex, sequence=2,
                                                    current=document(source, charts, high=2222000),
                                                    expected_base=base)
                # B must not overtake a holder of the source row lock.
                with b.cursor() as cb:
                    cb.execute("SET LOCAL lock_timeout='150ms'")
                    try:
                        slim.write_publication(cb, source, commit_id=uuid4().hex, sequence=2,
                                               current=document(source, charts, high=3333000),
                                               expected_base=base)
                    except errors.LockNotAvailable:
                        b.rollback()
                        result["lock_serialized"] = True
                    else:
                        b.rollback()
                        raise AssertionError("second writer overtook the source lock")
            # After A commits, B's stale baseline is rejected.
            with b, b.cursor() as cb:
                try:
                    slim.write_publication(cb, source, commit_id=uuid4().hex, sequence=2,
                                           current=document(source, charts, high=4444000),
                                           expected_base=base)
                except slim.SlimConflict:
                    b.rollback()
                    result["stale_after_commit"] = True
                else:
                    raise AssertionError("stale baseline was accepted after commit")
            with b, b.cursor() as cb:
                final = slim.write_publication(cb, source, commit_id=uuid4().hex, sequence=3,
                                               current=document(source, charts, high=5555000),
                                               expected_base=a_manifest["lastSnapshotKey"])
            result["fresh_baseline"] = final["sequence"] == 3
        finally:
            a.close(); b.close()
    finally:
        conn.close()
        cleanup(service, source)
    return result


def permissions(service):
    conn = connect(service)
    try:
        with conn, conn.cursor() as cur:
            result = {}
            checks = {
                "score_app_chart_score_select": ("da2_score_app", "da2_slim.chart_score", "SELECT"),
                "score_app_chart_score_insert": ("da2_score_app", "da2_slim.chart_score", "INSERT"),
                "score_app_song_select": ("da2_score_app", "da2_slim.song", "SELECT"),
                "score_app_song_update": ("da2_score_app", "da2_slim.song", "UPDATE"),
                "catalog_app_song_update": ("da2_catalog_app", "da2_slim.song", "UPDATE"),
                "catalog_app_chart_select": ("da2_catalog_app", "da2_slim.chart", "SELECT"),
                "catalog_app_chart_score_select": ("da2_catalog_app", "da2_slim.chart_score", "SELECT"),
                "catalog_owner_song_insert": ("da2_catalog_owner", "da2_slim.song", "INSERT"),
            }
            for name, (role, table, privilege) in checks.items():
                cur.execute("SELECT has_table_privilege(%s,%s,%s)", (role, table, privilege))
                result[name] = cur.fetchone()[0]
            cur.execute("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
              WHERE n.nspname='da2_slim' AND c.relacl IS NOT NULL
                AND EXISTS (SELECT 1 FROM unnest(c.relacl) a WHERE a::text LIKE '=%')""")
            result["public_acl_entries"] = cur.fetchone()[0]
            cur.execute("SELECT has_schema_privilege('da2_score_app','da2_slim','USAGE')")
            result["score_app_schema_usage"] = cur.fetchone()[0]
            assert result["score_app_chart_score_select"] and result["catalog_app_chart_select"]
            assert not result["catalog_app_chart_score_select"]
            assert not result["score_app_song_update"]
            assert result["public_acl_entries"] == 0
            return result
    finally:
        conn.close()


def adapter(service, run, charts):
    os.environ["TAIKO_DA2_RUN_ID"] = run
    os.environ.pop("TAIKO_DA2_MODE", None)
    import da2.runtime as runtime
    from contextlib import contextmanager
    @contextmanager
    def fake_session(domain, readonly=False):
        conn = connect(service)
        try:
            with conn.cursor() as cur:
                if readonly:
                    cur.execute("SET TRANSACTION READ ONLY")
                role = {"score":"da2_score_app","catalog":"da2_catalog_app"}.get(domain)
                if role:
                    cur.execute(f"SET LOCAL ROLE {role}")
                cur.execute(f"SET LOCAL search_path=pg_catalog,{domain}")
                cur.execute("SELECT set_config('taiko.run_id',%s,true)", (run,))
                yield cur
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
    original = runtime.session
    runtime.session = fake_session
    from taiko_store.publication import PublicationStore
    source = "qa-slim-adapter-" + uuid4().hex[:8]
    conn = connect(service)
    out = {}
    try:
        with conn, conn.cursor() as cur:
            slim.ensure_source(cur, source, "real", "unknown")
        store = PublicationStore("/tmp/da2-slim-adapter-unused", source)
        doc = document(source, charts, high=7770000)
        raw = json.dumps(doc, ensure_ascii=False).encode()
        tx = uuid4().hex
        with store.exclusive():
            receipt = store.commit({"current": raw}, transaction_id=tx)
        out["commit"] = {"files": sorted(receipt["files"]), "sequence": receipt["sequence"]}
        with store.shared():
            reader = store.reader()
            decoded = reader.decoded()
            assert len(decoded["songs"]) == 2
        out["read"] = True
        from da2.runtime_score_daily import archive as daily_archive
        with store.shared():
            with daily_archive(store, "v1-top20", writable=True) as days:
                days["2026-01-01"] = {"source": receipt["lastSnapshotKey"], "value": 1}
        with conn, conn.cursor() as cur:
            cur.execute(
                """SELECT payload->>'source' FROM score.daily_measurement
                   WHERE run_id=%s AND source_id=%s AND namespace='v1-top20' AND day='2026-01-01'""",
                (run, source),
            )
            assert cur.fetchone()[0] == receipt["lastSnapshotKey"]
        out["daily_archive"] = True
        with store.exclusive():
            again = store.commit({"current": raw}, transaction_id=tx)
        assert again["commitId"] == receipt["commitId"]
        out["retry"] = True
        history_name = "history/data_qa_adapter.json"
        with store.exclusive():
            hist = store.commit({history_name: json.dumps({"_meta":{"full":True},"songs":[]}).encode()},
                                transaction_id=uuid4().hex)
        assert history_name in hist["files"]
        out["history"] = True
        with store.exclusive():
            deleted = store.commit({"current": None}, transaction_id=uuid4().hex)
        assert "current" not in deleted["files"]
        out["delete"] = True
        with conn, conn.cursor() as cur:
            assert slim.current_document(cur, source) is None
            cur.execute("DELETE FROM score.outbox WHERE aggregate_id LIKE %s",
                        ("score/" + run + "/" + source,))
            slim.delete_source(cur, source)
            cur.execute("SELECT count(*) FROM score.daily_measurement WHERE source_id=%s", (source,))
            assert cur.fetchone()[0] == 0
    finally:
        runtime.session = original
        conn.close()
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    conn = connect(args.service)
    try:
        charts = chart_keys(conn)
    finally:
        conn.close()
    started = time.monotonic()
    report = {
        "direct": direct(args.service, charts),
        "concurrency": concurrency(args.service, charts),
        "permissions": permissions(args.service),
        "adapter": adapter(args.service, args.run, charts),
        "elapsed_seconds": time.monotonic() - started,
        "status": "passed",
    }
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    args.report.chmod(0o600)
    print(json.dumps(report, ensure_ascii=False, default=dict, sort_keys=True))

if __name__ == "__main__":
    main()
