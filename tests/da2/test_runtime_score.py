"""Real PostgreSQL, synthetic inputs and no access to legacy state or upstreams."""

import json
import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest

pytestmark = [pytest.mark.usefixtures("score_contracts"), pytest.mark.skipif(not os.getenv("DA2_TEST_SOCKET"), reason="requires private DA2 test cluster")]
ID = "10000001"
PRINCIPAL = "onebot_v11:90001"


def forbid(*a, **kw):
    pytest.fail("unexpected legacy database or network access")


@pytest.fixture
def isolated(tmp_path, monkeypatch, empty_score_database, request):
    import pymysql
    import requests

    from da2.db import SQL, install, laboratory
    from da2.runtime import activate

    run = str(uuid4())
    repo = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(repo / "packages/taiko-application/src"))
    monkeypatch.syspath_prepend(str(repo / "packages/python-memory-runtime"))
    root = tmp_path / "hidden"
    for key, value in dict(
        TAIKO_DA2_RUN_ID=run,
        TAIKO_RUNTIME_ENV_FILE=str(tmp_path / "none"),
        TAIKO_CENTER_ROOT=str(tmp_path),
        TAIKO_USERDATA_DIR=str(root),
    ).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(pymysql, "connect", forbid)
    monkeypatch.setattr(sqlite3, "connect", forbid)
    monkeypatch.setattr(requests.Session, "request", forbid)
    with laboratory() as conn:
        from da2 import catalog, control, growth_rules
        from taiko_bot.services.sync_dispatch_targets import get_sync_targets

        with monkeypatch.context() as initial:
            initial.delenv("TAIKO_DA2_RUN_ID")
            control.seed(conn, run, "fixture", "0.40.1", 10, 30, get_sync_targets())

        for domain in ("score", "principal", "growth"):
            install(conn, domain, SQL / (domain + ".sql"))
            if domain == "growth":
                rules = {name: (repo / "taiko_bot/makina" / name).read_bytes() for name in growth_rules.FILES}
                activate(conn, domain, run, rules=rules)
            else:
                activate(conn, domain, run)
        songs = json.dumps([dict(id=10, max_combo=[0, 0, 50], shelf_status=0, song_name="Test",
                                 level_1=0, level_2=0, level_3=4, level_4=7, level_5=0)]).encode()
        if getattr(request, "param", None) == "before-slim":
            # Historical import tests must start with catalog.item populated
            # and no SLIM rows, as at the actual cutover.
            install(conn, "catalog", SQL / "catalog.sql")
            activate(conn, "catalog", run)
            with conn, conn.cursor() as cur:
                cur.execute("INSERT INTO catalog.release(run_id,revision) VALUES(%s,'fixture')", (run,))
                for name in catalog.SLIM_NAMES:
                    cur.execute("INSERT INTO catalog.dataset VALUES(%s,%s,%s,%s,1,%s)",
                                (run, name, sha256(songs).hexdigest(), len(songs), songs))
                    cur.execute("""INSERT INTO catalog.item VALUES(%s,%s,0,NULL,'10',NULL,%s::jsonb->0)""",
                                (run, name, songs.decode()))
        else:
            catalog.seed(
                conn,
                run,
                dict(
                    zip(
                        catalog.FILES,
                        (
                            songs,
                            songs,
                            b'{"songs":{"10":{"title":"Test"}},"const_table":{"const_to_score":{"1.0":0.1}}}',
                            b"[]",
                            b"id,title,difficulty,totalNotes,sub_constant_1,main_constant,sub_constant_2,stamina,handspeed,burst,complex,rhythm\n10,Test,hard,50,4.0,4.5,5.0,4.1,4.2,4.3,4.4,4.5\n",
                        ),
                        strict=True,
                    )
                ),
            )
    yield root
    assert not root.exists()


def sparse(value=500):
    return {
        "profile": {"name": "QA"},
        "achievement": {},
        "songs": [{"song_no": "10", "level": 3, "high_score": value}],
    }


def example(value=500):
    # Complete wire shape rebuilt by the live SLIM projection.
    return {
        "profile": {"name": "QA"}, "achievement": {}, "dojo": None, "_meta": {},
        "songs": [dict(song_no=10, level=3, high_score=value, good_cnt=None, ok_cnt=None,
                       ng_cnt=None, combo_cnt=None, pound_cnt=None, best_score_rank=None, stage_cnt=None,
                       clear_cnt=None, full_combo_cnt=None, dondaful_combo_cnt=None)],
    }


def canonical(document):
    return json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def snapshot_bytes(document):
    # Historical receipts hash the actual jsonb bytes. Live receipts hash
    # the API document. Derive the expected bytes independently of storage.
    from da2.db import laboratory

    with laboratory() as conn, conn.cursor() as cur:
        cur.execute("SELECT %s::jsonb::text", (json.dumps(document),))
        return cur.fetchone()[0].encode()


def test_publication_lease_replay_and_rollback(isolated, monkeypatch):
    from da2.db import laboratory
    from da2.runtime import run_id, session
    from taiko_store import PublicationError, PublicationStore

    doc = example()
    doc["extended"] = [None, False, {}, {"nested/field~": 2**70}]
    raw = canonical(doc)
    archived = snapshot_bytes(doc)
    history = "history/data_20261214_111111_000001.json"
    changes = {"current": raw, history: raw}
    nonce = uuid4().hex

    def write(_):
        with PublicationStore(isolated, ID).exclusive() as store:
            return store.commit(changes, transaction_id=nonce)

    with ThreadPoolExecutor(3) as pool:
        first, *others = list(pool.map(write, range(3)))
    assert all(first == item for item in others) and first["sequence"] == 1
    with laboratory() as conn, conn.cursor() as cur:
        cur.execute("""SELECT payload#>>'{origin,logical_name}',payload->'data'
                       FROM da2_slim.score_snapshot WHERE source_id=%s ORDER BY 1""", (ID,))
        assert cur.fetchall() == [("current", doc), (history, doc)]
    assert first["files"][history] == {"sha256": sha256(archived).hexdigest(), "bytes": len(archived)}
    with PublicationStore(isolated, ID).shared() as store:
        reader = store.reader()
        assert reader.current_raw() == raw and reader.history_raw(Path(history).name) == archived
        assert reader.file_times("current")["mtime"] == first["fileMtimes"]["current"]
        monkeypatch.setattr(store.repository, "read_object", forbid)
        assert reader.document() == doc
        parent = reader.parent(max_metadata_bytes=10000)
        assert parent.publication["sequence"] == 0
        assert not parent.manifest["files"]
        with pytest.raises(FileNotFoundError):
            parent.current_raw()
    with pytest.raises(PublicationError):
        reader.document()
    with pytest.raises(PublicationError):
        with PublicationStore(isolated, ID).exclusive() as store:
            store.commit({"current": b"{}"}, transaction_id=nonce)
    with pytest.raises(PublicationError):
        with PublicationStore(isolated, ID).exclusive() as store:
            store.commit({"current": b'{"duplicate":1,"duplicate":2}'})
    with pytest.raises(RuntimeError):
        with PublicationStore(isolated, ID).exclusive() as store:
            store.commit({"current": None})
            raise RuntimeError("abort")
    with PublicationStore(isolated, ID).exclusive() as store:
        assert store.view() == first
        store.commit({"current": None, history: None})
        with pytest.raises(FileNotFoundError):
            store.reader().document()
        assert store.reader().parent(max_metadata_bytes=10000).document() == doc
    with session("score", readonly=True) as cursor:
        cursor.execute("""SELECT count(*) FROM da2_slim.score_snapshot
                          WHERE source_id=%s AND payload#>>'{origin,deleted}'='true'""", (ID,))
        assert cursor.fetchone() == (2,)
        cursor.execute("SELECT count(*) FROM score.outbox WHERE aggregate_id=%s", (f"score/{run_id()}/{ID}",))
        assert cursor.fetchone() == (2,)


def test_writers_and_locks(isolated, monkeypatch):
    from da2.runtime import run_id, session
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from taiko_bot.services import sync_dispatch_server as sync
    from taiko_store.reader import score_read_view

    monkeypatch.setattr(sync, "USERDATA_DIR", isolated)
    save_userdata(ID, example(), source="wahlap")
    with session("score") as cursor:
        cursor.execute(
            """INSERT INTO score.web_song_locks VALUES(
           %s,'runtime',nextval('score.song_lock_id_seq'),42,%s,10,3,1,now(),now())""",
            (run_id(), ID),
        )
    with score_read_view(isolated, ID) as view:
        first = view.manifest
    receipts = []
    save_userdata(ID, example(900), source="wahlap", on_commit=lambda receipt, _: receipts.append(receipt))
    assert [r["commitId"] for r in receipts] == [first["commitId"]]
    local = sync.read_local_userdata(ID)
    assert local.parsed["songs"][0]["high_score"] == 500
    assert json.loads(local.raw_buffer) == local.parsed
    sync.write_local_snapshot(ID, local.parsed)
    with score_read_view(isolated, ID) as view:
        assert view.decoded()["songs"][0]["high_score"] == 500
        names = sorted(view.history_names())
        # The locked pull produced no business change. The explicit local
        # snapshot below is a separate request for a history checkpoint.
        assert len(names) == 2
        assert view.document("history/" + names[0])["_meta"]["full"] is True
        assert view.document("history/" + names[-1])["songs"] == []


def test_play_count_advances_once_when_pb_unchanged(isolated):
    from da2.runtime import run_id, session
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from taiko_store.reader import score_read_view

    for count in (1, 1, 2, 2):
        doc = sparse()
        doc["songs"][0]["stage_cnt"] = count
        save_userdata(ID, doc, source="wahlap")
    with score_read_view(isolated, ID) as view:
        assert len(view.history_names()) == 2
        assert view.document()["songs"][0]["stage_cnt"] == 2
    with session("score", readonly=True) as cur:
        cur.execute("SELECT count(*) FROM score.outbox WHERE aggregate_id=%s", (f"score/{run_id()}/{ID}",))
        assert cur.fetchone() == (2,)


def test_independent_pipe_writer(isolated):
    from taiko_store.reader import score_read_view

    commands = [
        dict(method="put", key="current", body=canonical(example()).decode()),
        dict(method="read-object", key="current", staged=True),
        dict(method="publish", transactionId=uuid4().hex),
        dict(method="read-object", key="current"),
        dict(method="finish"),
    ]
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "taiko_store.bridge",
            "--mode",
            "write",
            "--identity",
            ID,
            "--root",
            str(isolated),
        ],
        input="".join(json.dumps(command) + "\n" for command in commands),
        text=True,
        capture_output=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    with score_read_view(isolated, ID) as view:
        import base64

        assert lines[0]["storage"] == "postgres"
        assert lines[2] == lines[4]
        assert base64.b64decode(lines[2]["chunk"]) == view.current_raw()
        assert view.manifest == lines[3]["view"]
        assert view.document() == example()


def bind(action, value, **kw):
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding

    return mutate_bot_binding(PRINCIPAL, action, value=value, connection_factory=forbid, **kw)


def test_binding_and_token(isolated, monkeypatch):
    # First acquisition refuses IDs preserved by an earlier run.
    ID = str(10**15 + uuid4().int % 10**15)
    from taiko_bot.runtime.player.center import public_score_token as tokens
    from taiko_bot.runtime.player.center.binding_snapshot import native_binding
    from taiko_bot.runtime.player.center.bot_binding_metadata import (
        read_bot_binding_metadata,
    )
    from da2 import wahlap

    def refresh(identity):
        assert identity == ID
        return example()

    monkeypatch.setattr(wahlap, "fetch_for_bot", refresh)
    assert bind("upsert", ID, source="wahlap").first_binding
    entry = bind("upsert", "10000002", source="hiroba").entry
    assert read_bot_binding_metadata([PRINCIPAL], connection_factory=forbid)[PRINCIPAL] == entry
    assert native_binding(forbid, PRINCIPAL).player_id == "10000002"
    bind("switch", 0)
    with pytest.raises(tokens.PublicScoreTokenError) as e:
        tokens.issue_public_score_token_for_taiko_id(ID, identity_key=PRINCIPAL)
    assert e.value.status_code == 403
    bind("switch", 1)
    assert bind("remove", "u2").entry["ids"] == [ID]
    first = tokens.issue_public_score_token_for_taiko_id(ID, identity_key=PRINCIPAL)["token"]
    second = tokens.issue_public_score_token_for_taiko_id(ID, identity_key=PRINCIPAL)["token"]
    with pytest.raises(tokens.PublicScoreTokenError) as e:
        tokens.fetch_latest_userdata_by_token(first)
    assert e.value.status_code == 401
    assert tokens.fetch_latest_userdata_by_token(second)["data"]["songs"] == example()["songs"]
    assert tokens.get_public_score_token_status(ID, identity_key=PRINCIPAL)["last_used_at"]
    assert tokens.revoke_public_score_token_for_taiko_id(ID, identity_key=PRINCIPAL)["revoked"]
    with pytest.raises(tokens.PublicScoreTokenError) as e:
        tokens.fetch_latest_userdata_by_token(second)
    assert e.value.status_code == 401
    assert bind("remove", ID, force_last=True).entry is None


def test_public_token_revoked_during_pull_cannot_publish(isolated, monkeypatch):
    from da2 import wahlap
    from taiko_bot.runtime.player.center import public_score_token as tokens
    from da2.runtime import session, run_id

    bind("upsert", ID, source="wahlap")
    token = tokens.issue_public_score_token_for_taiko_id(ID, identity_key=PRINCIPAL)["token"]

    def revoke(identity):
        assert identity == ID
        assert tokens.revoke_public_score_token_for_taiko_id(ID, identity_key=PRINCIPAL)["revoked"]
        return example()

    monkeypatch.setattr(wahlap, "fetch_for_bot", revoke)
    with pytest.raises(tokens.PublicScoreTokenError) as error:
        tokens.fetch_latest_userdata_by_token(token)
    assert error.value.status_code == 401
    with session("score", readonly=True) as cursor:
        cursor.execute("SELECT count(*) FROM score.commit_record WHERE run_id=%s", (run_id(),))
        assert cursor.fetchone() == (0,)


def test_native_wahlap_and_merged_bind(isolated, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "PRINCIPAL", f"onebot_v11:{uuid4().int % 10**14}")
    virtual = "u0_" + PRINCIPAL.replace(":", "_")
    from da2.runtime import session
    from taiko_bot.runtime.player.center.native_wahlap_update import (
        NativeWahlapDenied,
        update_native_wahlap,
    )
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from taiko_store.merged_materialization import materialize
    from taiko_store.reader import score_read_view

    def acquire(identity, *, publication_store):
        save_userdata(identity, example(), source="wahlap", publication_store=publication_store)
        return 0

    def update():
        return update_native_wahlap(
            PRINCIPAL,
            ID,
            connection_factory=forbid,
            userdata_root=isolated,
            include_image=False,
            sync=acquire,
        )

    bind("upsert", ID, source="wahlap")
    assert update()["ok"]
    other = "10000002"
    bind("upsert", other, source="wahlap")
    with pytest.raises(NativeWahlapDenied):
        update()
    save_userdata(other, example(700), source="wahlap")
    bind("switch", 1)
    bind("switch", 0)
    materialize(isolated, PRINCIPAL, [ID, other], ID, virtual)
    with score_read_view(isolated, virtual) as view:
        assert view.document()["_meta"]["merge_topology"] == [ID, other]
        assert view.history_names() and view.manifest["dependencyHash"]
    with session("score", readonly=True) as cur:
        cur.execute("""SELECT jsonb_array_elements_text(extra#>'{meta,merge_topology}')
                       FROM da2_slim.score_source WHERE id=%s AND kind='merged'""", (virtual,))
        assert sorted(row[0] for row in cur) == [ID, other]


@pytest.mark.parametrize("isolated", ["before-slim"], indirect=True)
def test_verified_promotion_reuses_imported_history(isolated, monkeypatch):
    from hashlib import sha256

    from da2.db import laboratory
    from da2.engine import Engine
    from da2.runtime import run_id, session
    from da2.runtime_score_import import promote
    from da2.score_repo import import_source
    from da2.snapshot import Snapshot
    from taiko_store import PublicationStore

    path = isolated.parent / "fixture"
    target = run_id()
    raw = canonical(example())
    key = "score/" + sha256(ID.encode()).hexdigest()
    with monkeypatch.context() as offline:
        offline.delenv("TAIKO_DA2_RUN_ID")
        with PublicationStore(path, ID).exclusive() as store:
            original = store.commit({"current": raw, "history/data_20260102_012345.json": raw})
    with laboratory() as conn:
        source = Engine(conn, "score", "fixture", str(uuid4()), "1")
        assert import_source(source, Snapshot(path, ID)) == "verified"
        path.rename(isolated.parent / "offline-only")
        assert promote(conn, source.run, target, key)
        from da2.slim.migrate import migrate
        migrate(conn, target)
        with PublicationStore(isolated, ID).exclusive() as store:
            assert store.reader().current_raw() == raw
            assert store.reader().document() == example()
            updated = store.commit({"current": json.dumps(example(999)).encode()})
            assert updated["sequence"] == original["sequence"] + 1
            assert updated["previousCommitId"] == original["commitId"]
            assert store.reader().parent(max_metadata_bytes=10240).document() == example()
        assert not promote(conn, source.run, target, key)
        with PublicationStore(isolated, ID).shared() as store:
            assert store.reader().document() == example(999)
        with session("score", readonly=True) as cursor:
            cursor.execute(
                "SELECT sequence FROM score.outbox WHERE aggregate_id=%s", (f"score/{target}/{ID}",)
            )
            assert cursor.fetchall() == [(1,)]
        assert source.block(key, "test_quarantine") == "quarantined"
        with pytest.raises(ValueError):
            promote(conn, source.run, target, key)


@pytest.fixture
def authority(isolated):
    from da2.db import laboratory, transaction
    from da2.runtime import activate, run_id
    from taiko_bot.runtime.player.center import account_sync as sync

    run = run_id()
    session_key, developer_key = (uuid4().hex + uuid4().hex for _ in range(2))
    binding = {"id": "88", "taiko_id": ID, "source": "wahlap", "manual_account_id": None}
    targets = ["sakura-bot"]
    digest = sync.sync_request_hash(42, sync.capture_viewer_binding(binding), targets)
    job = dict(requestId=uuid4().hex, userId=42, binding=binding, targetIds=targets, requestHash=digest)
    with laboratory() as conn:
        with conn, conn.cursor() as cursor:
            cursor.execute("SELECT to_regnamespace('identity'),to_regnamespace('product')")
            if None in cursor.fetchone():
                pytest.skip("requires the companion Viewer schemas")
        for domain in ("identity", "product"):
            activate(conn, domain, run)
        with transaction(conn, "identity", "loader") as cur:
            cur.execute(
                """INSERT INTO identity.web_user_accounts(run_id,partition_key,id,username,email,password_hash,email_verified,created_at,updated_at)
                VALUES (%s,'runtime',42,'qa','qa@example.invalid','disabled',1,now(),now())""",
                (run,),
            )
            cur.execute(
                """INSERT INTO identity.web_taiko_bindings(run_id,partition_key,id,user_id,taiko_id,source,is_current,mydon_showcase_layout,created_at,updated_at)
                VALUES (%s,'runtime',88,42,%s,'wahlap',1,'qa',now(),now())""",
                (run, ID),
            )
            cur.execute(
                """INSERT INTO identity.web_user_sessions VALUES (%s,'runtime',%s,42,now()+interval '1 day',now(),now())""",
                (run, session_key),
            )
        with transaction(conn, "product", "loader") as cur:
            cur.execute(
                """INSERT INTO product.web_data_sync_receipts VALUES (%s,'runtime',%s,%s,42,%s,NULL,NULL,now())""",
                (run, job["requestId"], digest, ID),
            )
            cur.execute(
                """INSERT INTO product.web_developer_applications(run_id,id,user_id,status)
             VALUES(%s,67,42,'approved')""",
                (run,),
            )
            cur.execute(
                """INSERT INTO product.web_developer_tokens(run_id,partition_key,id,user_id,application_id,token_hash,token_mask,status,issued_at,created_at,updated_at)
             VALUES(%s,'runtime',77,42,67,%s,'qa','active',now(),now(),now())""",
                (run, developer_key),
            )
    actor = dict(kind="session", userId=42, credential=session_key)
    developer = dict(kind="developer", userId=42, credential=developer_key, tokenId="77")
    return job, actor, developer


def test_sync_fence_survives_interruption(isolated, authority, monkeypatch):
    from da2.runtime import run_id, session
    from taiko_bot.runtime.player.center import account_sync as sync
    from taiko_store import PublicationStore

    request, _, _ = authority
    calls = []

    def interrupted(identity, *, publication_store):
        calls.append(True)
        sync.dispatcher.write_local_snapshot(identity, example(), publication_store=publication_store)
        raise OSError

    monkeypatch.setattr(sync.dispatcher, "refresh_userdata_from_wahlap", interrupted)
    for expected in (503, 409):
        with pytest.raises(sync.AccountSyncError) as e:
            sync.run_account_sync(request, connection_factory=forbid, userdata_root=isolated)
        assert e.value.status == expected
    assert len(calls) == 1
    with session("score", readonly=True) as cur:
        cur.execute(
            "SELECT status FROM score.outbox WHERE aggregate_id=%s",
            (f"score-sync/{run_id()}/{request['requestId']}",),
        )
        assert cur.fetchone() == ("unknown",)
    with PublicationStore(isolated, ID).shared() as store:
        assert store.view() is None


def test_private_source_writer_reproves_owner_and_developer(isolated, authority, monkeypatch):
    from da2.db import laboratory, transaction
    from da2.runtime import run_id
    from taiko_bot.runtime.player.center.source_mutation import (
        SourceAuthorityError,
        run_source_mutation,
    )
    from taiko_bot.services import sync_dispatch_server as sync

    job, actor, developer = authority
    calls = []

    def refresh(identity, *, publication_store):
        calls.append(True)
        sync.write_local_snapshot(identity, example(), publication_store=publication_store)

    monkeypatch.setattr(sync, "refresh_userdata_from_wahlap", refresh)

    def update(actor, grant, operation):
        request = dict(
            actor=actor,
            grant=grant,
            scope="wahlap_update",
            source=ID,
            operationId=operation,
            email="",
            password="",
            includeImage=False,
            showAll=False,
        )
        return run_source_mutation(
            request, connection_factory=forbid, userdata_root=isolated, cache_root=isolated
        )

    owner = {"kind": "owner", "binding": job["binding"]}
    app = {"kind": "developer", "applicationId": "67"}
    operation = uuid4().hex
    # Each authorized pull publishes once, including the local target.
    assert update(actor, owner, operation)["sequence"] == 1
    with pytest.raises(SourceAuthorityError) as e:
        update(actor, owner, operation)
    assert e.value.status == 409
    from da2_identity.repository import IdentityRepository

    with laboratory() as conn:
        assert IdentityRepository(conn, run_id()).revoke(actor["credential"])
    with pytest.raises(SourceAuthorityError):
        update(actor, owner, uuid4().hex)
    assert len(calls) == 1
    assert update(developer, owner, uuid4().hex)["sequence"] == 2
    assert update(developer, app, uuid4().hex)["sequence"] == 3
    with laboratory() as conn, transaction(conn, "identity", "loader") as cur:
        cur.execute(
            """INSERT INTO identity.web_taiko_binding_revocations
             VALUES(%s,'runtime',%s,42,88,%s,'wahlap',0,now())""",
            (run_id(), uuid4().hex, ID),
        )
    for auth, grant in [
        (actor, owner),
        (developer, owner),
        (actor, app),
        (developer, {**app, "applicationId": "68"}),
    ]:
        with pytest.raises(SourceAuthorityError) as e:
            update(auth, grant, uuid4().hex)
        assert e.value.status == 403
    assert len(calls) == 3


def test_daily_namespace_shared_write_and_readonly(isolated):
    from taiko_bot.runtime.player.center.taikob_v2_data import load_v2_snapshot
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from taiko_store import PublicationError, PublicationStore
    from taiko_store.daily import daily_archive

    assert load_v2_snapshot(force_refresh=True).song_map
    save_userdata(ID, example(), source="wahlap")
    with PublicationStore(isolated, ID).shared() as store:
        with daily_archive(store, "v2-top20", writable=False) as days:
            assert days
        with daily_archive(store, "test") as days:
            days["2026-01-01"] = {"value": 1}
        with pytest.raises(PublicationError):
            with daily_archive(store, "test", writable=False) as days:
                days["2026-01-01"]["value"] = 2
        with daily_archive(store, "test", writable=False) as days:
            assert days == {"2026-01-01": {"value": 1}}


def test_hiroba_writer_concurrent_admission(isolated):
    from taiko_bot.runtime.player.center.hiroba import cooldown, sync
    from taiko_store.reader import score_read_view

    with ThreadPoolExecutor(4) as workers:
        admissions = list(workers.map(cooldown.acquire_hiroba_sync_slot, [ID] * 4))
    assert admissions.count(None) == 1
    assert cooldown.peek_hiroba_sync_cooldown(ID)
    cooldown.release_hiroba_sync_slot(ID)
    assert cooldown.peek_hiroba_sync_cooldown(ID) is None
    sync._save_hiroba_userdata_from_pages(
        taiko_no=ID,
        profile=sync.HirobaProfile(ID),
        achievement={},
        genre_pages=[{} for _ in sync.GENRES],
        started_at=None,
        get_detail_client=forbid,
        levels=None,
        max_workers=1,
        request_delay=0,
        progress=None,
    )
    with score_read_view(isolated, ID) as view:
        assert view.document()["_meta"]["source"] == "hiroba"
        assert len(view.history_names()) == 1


@pytest.mark.parametrize("isolated", ["before-slim"], indirect=True)
@pytest.mark.parametrize("unresolved", [True, False])
def test_trusted_current_excludes_deletions_and_incomplete_history(isolated, monkeypatch, unresolved):
    from hashlib import sha256

    import psycopg2

    from da2.db import laboratory, transaction
    from da2.payload import engine
    from da2.runtime import run_id, session
    from da2.runtime_current_import import check as project
    from da2.runtime_score import PostgresScoreRepository
    from da2.score_repo import ScoreRepository, import_deleted, import_source
    from da2.snapshot import Material, Snapshot
    from da2.verify_current import check
    from taiko_store import PublicationError, PublicationStore
    from taiko_store.daily import daily_archive
    from taiko_store.merged_materialization import materialize
    from taiko_store.reader import read_current_json, score_read_view

    body = canonical(example())
    digest = sha256(body).hexdigest()
    target = run_id()
    root = isolated.parent / "legacy"
    legacy = "10000002"
    absent = "10000003"
    deleted = "10000004"
    drift = "10000005"
    with laboratory() as conn:
        source = engine(conn, str(uuid4()))
        with monkeypatch.context() as offline:
            offline.delenv("TAIKO_DA2_RUN_ID")
            for sid in (ID, legacy, absent, deleted, drift):
                if sid == legacy:
                    (root / (sid + "data.json")).write_bytes(body)
                else:
                    with PublicationStore(root, sid).exclusive() as store:
                        first = store.commit({"current": body, "history/data_20260202_101010.json": body})
                        if sid == ID:
                            (store.commits / (first["previousCommitId"] + ".json")).unlink()
                        if sid == absent:
                            store.commit({"current": None})
                import_source(source, Snapshot(root, sid))
            if unresolved:
                import_deleted(source, "no-manifest", {deleted + "data.json": Material(body, digest, 1, 2)})
            else:
                import_deleted(source, f"{deleted}-{uuid4().hex}", {})
            source.block("score/" + sha256(drift.encode()).hexdigest(), "watermark_drift")
            delta = engine(conn, str(uuid4()))
            import_source(delta, Snapshot(root, drift))
            root.rename(isolated.parent / "offline")
        stats = check(conn, source.run, expected_sources=5)
        assert stats["excluded"] == {
            "deletion_evidence": 1,
            "no_active_current": 1,
            "unresolved_watermark": 1,
        }
        assert stats["deletions"]["without_manifest"] == 1
        verified = check(conn, source.run, delta=delta.run, expected_sources=5)
        assert verified["counts"]["trusted"] == 3
        assert verified["counts"]["headless"] == verified["counts"]["managed_current_only"] == 1
        kwargs = dict(delta=delta.run, expected_sources=5)
        first = project(conn, source.run, target, activate_projection=True, **kwargs)
        second = project(conn, source.run, target, activate_projection=True, **kwargs)
        assert first["counts"]["promoted"] == second["counts"]["resumed"] == 3
        assert first["sha256"] == second["sha256"] == verified["sha256"]
        assert verified == project(conn, source.run, target, **kwargs)
        from da2.runtime_score_import import promote

        with pytest.raises(ValueError, match="current-only"):
            promote(conn, delta.run, target, "score/" + sha256(drift.encode()).hexdigest())
        with pytest.raises(ValueError, match="dedicated"):
            project(conn, delta.run, source.run, activate_projection=True)
        assert ScoreRepository(conn, source.run).current(ID) is None
        assert ScoreRepository(conn, target).current(ID) == example()
        assert ScoreRepository(conn, target).current(deleted) is None
        with transaction(conn, "score", "loader") as cursor:
            cursor.execute(
                "SELECT count(*) FROM score.partition WHERE run_id=%s AND status='quarantined'", (source.run,)
            )
            assert cursor.fetchone()[0] >= 4
    # Both a verified import without a journal and a brand-new card must
    # reach score admission. Taking the provider slot grants no write access.
    from taiko_bot.runtime.player.center.hiroba import cooldown
    from taiko_bot.runtime.player.center.source_mutation import AuthorizedPublicationStore

    for sid in (legacy, "123456789012"):
        assert cooldown.acquire_hiroba_sync_slot(sid) is None
        assert cooldown.peek_hiroba_sync_cooldown(sid)
        assert cooldown.acquire_hiroba_sync_slot(sid)
        cooldown.release_hiroba_sync_slot(sid)
        assert cooldown.peek_hiroba_sync_cooldown(sid) is None
        with pytest.raises(PublicationError), AuthorizedPublicationStore(isolated, sid).exclusive() as store:
            store.commit({"current": body})
        denied = PublicationStore(isolated, sid)
        denied.repository.hiroba_actor = (PRINCIPAL, True)
        with pytest.raises(psycopg2.errors.RaiseException, match="invalid native scope|native source not active"):
            with denied.exclusive():
                pytest.fail("unauthorized score write")

    with session("score") as cursor:
        cursor.execute("UPDATE score.source SET kind='managed' WHERE source_id=%s", (ID,))
        assert cursor.rowcount == 0
    with pytest.raises(psycopg2.errors.InsufficientPrivilege), session("score") as cursor:
        cursor.execute(
            "INSERT INTO score.source_gap VALUES(%s,%s,%s,'invalid','x',NULL)",
            (target, "score/" + sha256(ID.encode()).hexdigest(), ID),
        )
    with session("score", readonly=True) as cursor:
        for table in ("head", "commit_record", "tombstone", "visible_document"):
            cursor.execute(f"SELECT count(*) FROM score.{table}")
            assert cursor.fetchone() == (0,)
        refs = ScoreRepository.current_documents(cursor, target)
        assert set(refs) == {ID, legacy, drift}
        for ref in refs.values():
            assert ref.kind == "current_only" and ref.digest == digest and ref.mtime_ns > 0
            assert ScoreRepository.load_current(cursor, ref) == example()
    # There is no journal or authority to publish from an old seal.
    for sid in (ID, legacy, drift):
        with score_read_view(isolated, sid) as view:
            assert view.publication is None and view.manifest is None
            with pytest.raises(FileNotFoundError):
                view.history_raw("data_20260202_101010.json")
            with pytest.raises(PublicationError):
                with daily_archive(view.store) as days:
                    days["2026-02-03"] = {"rating": 1}
        with pytest.raises(PublicationError), AuthorizedPublicationStore(isolated, sid).exclusive() as store:
            store.commit({"current": body})
    from da2.slim.migrate import migrate

    with laboratory() as conn:
        if unresolved:
            with pytest.raises(ValueError, match="legacy deletion evidence"):
                migrate(conn, target)
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM da2_slim.score_source")
                assert cur.fetchone() == (0,)
            return
        migrate(conn, target)
    # The cutover gives each imported score a SLIM receipt, keeping its
    # sealed digest and no historical rows. No publisher grant is transferred.
    with session("score", readonly=True) as cursor:
        cursor.execute("""SELECT source_id,payload#>>'{origin,storage_kind}',payload#>>'{origin,source_digest}'
                          FROM da2_slim.score_snapshot ORDER BY source_id""")
        assert cursor.fetchall() == [(sid, "current_only", digest) for sid in (ID, legacy, drift)]
        cursor.execute("SELECT id FROM da2_slim.score_source WHERE extra->>'excluded'='true' ORDER BY id")
        assert cursor.fetchall() == [(absent,), (deleted,)]
    publications = {}
    for sid in (ID, legacy, drift):
        with score_read_view(isolated, sid) as view:
            publications[sid] = view.publication
            assert view.manifest["files"]["current"]["sha256"] == digest
            assert view.document() == example() and view.current_raw() == body
            assert view.file_times("current")["mtime"] > 0
            assert view.history_names() == []
            with pytest.raises(FileNotFoundError):
                view.history_raw("data_20260202_101010.json")
            with pytest.raises(PublicationError):
                with daily_archive(view.store, writable=False) as days:
                    days["2026-02-03"] = {"rating": 1}
        with pytest.raises(PublicationError), AuthorizedPublicationStore(isolated, sid).exclusive() as store:
            store.commit({"current": body})
    with pytest.raises(PublicationError):
        materialize(isolated, PRINCIPAL, [ID, legacy], ID, "merged")
    from taiko_bot.runtime.player.center.tinfo_provider import (
        TinfoDenied,
        TinfoHostProvider,
    )

    with pytest.raises(PublicationError):
        with PublicationStore(isolated, deleted).exclusive():
            pytest.fail("excluded account acquired implicit write grant")
    bind("upsert", ID, source="wahlap")
    provider = TinfoHostProvider(connection_factory=forbid, userdata_root=isolated)
    monkeypatch.setattr(PostgresScoreRepository, "read_object", forbid)
    prepared = provider.prepare(PRINCIPAL, PRINCIPAL, summary_command=True)
    assert prepared.current["songs"][0]["high_score"] == 500
    assert prepared.provenance.current_view == sha256(canonical(publications[ID])).hexdigest()
    with pytest.raises(TinfoDenied):
        provider.prepare("onebot_v11:99999", PRINCIPAL)
    bind("remove", ID, force_last=True)
    with pytest.raises(TinfoDenied):
        provider.verify(prepared)
    monkeypatch.setattr(PostgresScoreRepository, "receipt", forbid)
    assert read_current_json(isolated, legacy) == example()
    assert read_current_json(isolated, ID) == example()
    for sid in (absent, deleted):
        with pytest.raises(FileNotFoundError):
            read_current_json(isolated, sid)


def test_tombstone_blocks_implicit_reacquisition_and_measurements(isolated, monkeypatch):
    from taiko_bot.runtime.player.center import public_score_token as tokens
    from taiko_bot.runtime.player.center.native_wahlap_update import (
        NativeWahlapUnavailable,
        update_native_wahlap,
    )
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from taiko_bot.services.sync_dispatch_server import write_local_snapshot
    from taiko_store import PublicationError, PublicationStore
    from taiko_store.daily import daily_archive
    from taiko_store.reader import read_current_json

    bind("upsert", ID, source="wahlap")
    save_userdata(ID, example(), source="wahlap")
    token = tokens.issue_public_score_token_for_taiko_id(ID, identity_key=PRINCIPAL)["token"]
    with PublicationStore(isolated, ID).exclusive() as store:
        store.commit({"current": None})
        with pytest.raises(PublicationError):
            store.commit({"current": json.dumps(example()).encode()})
    with pytest.raises(FileNotFoundError):
        read_current_json(isolated, ID)
    with PublicationStore(isolated, ID).shared() as store:
        with daily_archive(store, writable=False) as days:
            assert days == {}
    with pytest.raises(PublicationError):
        write_local_snapshot(ID, example())
    monkeypatch.setattr(tokens, "getUserData", forbid)
    with pytest.raises(tokens.PublicScoreTokenError):
        tokens.fetch_latest_userdata_by_token(token)
    with pytest.raises(NativeWahlapUnavailable):
        update_native_wahlap(
            PRINCIPAL, ID, connection_factory=forbid, userdata_root=isolated, include_image=False, sync=forbid
        )
    assert tokens.revoke_public_score_token_for_taiko_id(ID, identity_key=PRINCIPAL)["revoked"]


def test_daily_pipe_returns_current_pg_namespace(isolated):
    from taiko_store import PublicationStore
    from taiko_store.daily import daily_archive

    frozen = {day: {"dimensions": {"test": 0.25}, "rating": i}
              for i, day in enumerate(["2026-01-01", "2026-01-02", "2026-01-03", "2765-01-01"])}
    with PublicationStore(isolated, ID).exclusive() as store:
        store.commit({"current": json.dumps(example()).encode()})
        with daily_archive(store) as days:
            days.update(frozen)
    child = subprocess.run(
        [
            sys.executable,
            "-m",
            "taiko_store.bridge",
            "--mode",
            "read",
            "--identity",
            ID,
            "--root",
            str(isolated),
        ],
        input='{"method":"read-daily"}\n'
              '{"method":"read-daily","window":{"from":"2026-01-02","to":"2026-01-03"}}\n'
              '{"method":"read-daily","window":{"from":"2026-01-01","to":"2026-01-01"}}\n'
              '{"method":"read-daily","window":{"from":"2026-01-04","to":"2026-01-04"}}\n'
              '{"method":"finish"}\n',
        text=True,
        capture_output=True,
        timeout=20,
        check=True,
    )
    lines = child.stdout.splitlines()
    assert json.loads(lines[1]) == {"version": 1, "namespace": "v1-top20", "days": frozen}
    assert json.loads(lines[2])["days"] == {k: frozen[k] for k in ("2026-01-02", "2026-01-03")}
    assert json.loads(lines[3])["days"] == {"2026-01-01": frozen["2026-01-01"]}
    assert json.loads(lines[4])["days"] == {}
    with PublicationStore(isolated, ID).shared() as store, daily_archive(store, writable=False) as days:
        assert days == frozen


def test_bearer_preserves_unarchived_score_and_reproves_grant(isolated, monkeypatch):
    from hashlib import sha256

    from taiko_bot.runtime.player.center import public_score_token as tokens
    from da2 import wahlap
    from taiko_store import PublicationError, PublicationStore

    bind("upsert", ID, source="wahlap")
    store = PublicationStore(isolated, ID)
    doc = {**example(), "_meta": {"source": "wahlap"}}
    raw = canonical(doc)
    archived = snapshot_bytes(doc)
    with store.exclusive():
        previous = store.commit({"current": canonical(example(400))})
        first = store.commit({"current": raw, "history/data_initial.json": b"{}"})
        assert previous["sequence"] == 1 and first["sequence"] == 2
    with pytest.raises(PublicationError), store.exclusive():
        store.commit({"current": b"{"})
    with store.shared():
        assert store.view() == first
        assert store.reader().current_raw() == raw
    token = tokens.issue_public_score_token_for_taiko_id(ID, identity_key=PRINCIPAL)["token"]

    monkeypatch.setattr(wahlap, "fetch_for_bot", lambda identity: example(800))
    assert tokens.fetch_latest_userdata_by_token(token)["data"]["songs"] == example(800)["songs"]
    with store.shared():
        view = store.reader()
        committed = view.publication
        assert committed["sequence"] == 3
        assert view.history_raw("data_initial.json") == b"{}"
        parent = view.parent(max_metadata_bytes=1 << 20)
        assert parent.current_raw() == archived
        # History-only publications do not manufacture a new current.
        assert parent.publication == {"sequence": 2, "commitId": first["commitId"]}
        assert parent.history_names() == ["data_initial.json"]
        [name] = [key for key in view.history_names() if "legacy-baseline" in key]
        preserved = view.document("history/" + name)
        store.repository.cursor.execute("""SELECT payload#>>'{origin,parent}'
            FROM da2_slim.score_snapshot WHERE source_id=%s AND payload#>>'{origin,logical_name}'=%s""",
            (ID, "history/" + name))
        assert store.repository.cursor.fetchall() == [(first["commitId"],)]
        assert preserved["songs"] == example()["songs"]
        assert preserved["_meta"]["baseline_original_sha256"] == sha256(raw).hexdigest()
        [delta] = set(view.history_names()) - set(parent.history_names()) - {name}
        assert view.document("history/" + delta)["_meta"]["full"] is False

    # Simulate revocation after optimistic lookup and before taking the source lease.
    resolve = tokens._resolve_token_binding

    def revoke_after_lookup(cursor, token_hash, *, lock=False):
        result = resolve(cursor, token_hash, lock=lock)
        if not lock:
            assert tokens.revoke_public_score_token_for_taiko_id(ID, identity_key=PRINCIPAL)["revoked"]
        return result

    monkeypatch.setattr(tokens, "_resolve_token_binding", revoke_after_lookup)
    monkeypatch.setattr(tokens, "_load_local_userdata", forbid)
    monkeypatch.setattr(wahlap, "fetch_for_bot", forbid)
    with pytest.raises(tokens.PublicScoreTokenError) as error:
        tokens.fetch_latest_userdata_by_token(token)
    assert error.value.status_code == 401
    with store.shared():
        assert store.reader().publication == committed


def test_trend_retains_frozen_day_after_snapshot_retention(isolated, monkeypatch):
    from datetime import datetime

    from taiko_bot.runtime.player.center import b30_daily, b30_history
    from taiko_store import PublicationStore
    from taiko_store.daily import daily_archive

    store = PublicationStore(isolated, ID)
    captured = datetime(2026, 1, 2, 12)
    with store.exclusive():
        store.commit({"current": json.dumps(example()).encode()})
        with daily_archive(store) as days:
            b30_daily.store_measurement(days, captured, {"test": 0.5}, 1, 2)
    assert not isolated.exists()
    with store.shared():
        assert not store.reader().history_names()
        monkeypatch.setattr(b30_history, "load_rating_config", forbid)
        assert b30_history._build_daily_rating_points_from_view(
            ID, snapshots=[], _publication_store=store
        ) == ("ok", [(captured, {"test": 0.5}, 1)])


def test_batch_and_single_select_the_same_current_with_alias_and_extensions(isolated, monkeypatch):
    from da2.runtime import run_id, session
    from da2.score_repo import ScoreRepository as scores
    from taiko_store import PublicationStore

    doc = example()
    doc["profile"]["gameCostume"] = {"title": "達人"}
    doc["songs"] = [
        {"song_no": "00010", "level": 3, "high_score": 710000, "option_flg": [0, 1, 2, "03"]},
        {"song_no": 20, "level": 3, "high_score": 990000, "good_cnt": 123, "_manual_override": True},
        {"song_no": 10, "level": 4, "high_score": 930000, "tone_flg": [4], "ng_cnt": None},
        {"song_no": 30, "level": 5, "high_score": 900000},
    ]
    from da2.db import laboratory
    from da2.engine import Engine
    from da2.runtime_score_import import promote
    from da2.score_repo import import_source
    from da2.snapshot import Snapshot

    path = isolated.parent / "legacy"
    with monkeypatch.context() as offline:
        offline.delenv("TAIKO_DA2_RUN_ID")
        with PublicationStore(path, ID).exclusive() as store:
            old = store.commit({"current": json.dumps(example()).encode()})
            receipt = store.commit({"current": json.dumps(doc).encode()})
    with laboratory() as conn:
        source = Engine(conn, "score", "fixture", str(uuid4()), "1")
        assert import_source(source, Snapshot(path, ID)) == "verified"
        assert promote(conn, source.run, run_id(), "score/" + sha256(ID.encode()).hexdigest())
    with session("score", readonly=True) as cur:
        run = run_id()
        refs = scores.current_documents(cur, run)
        assert refs == scores.current_documents(cur, run, [ID, ID, "10000002"])
        assert set(refs) == {ID}
        ref = refs[ID]
        assert ref.revision == receipt["commitId"] != old["commitId"]
        assert scores.load_current(cur, ref) == doc
        assert scores.current_for_profile(cur, run, ID, title_only=True)["title"] == "達人"
        opts = dict(song_no=10, aliases={10: 20})
        row = scores.current_for_profile(cur, run, ID, **opts)
        assert row["songNo"] == 20 and len(row["songs"]) == 2
        assert row["songs"][0] == doc["songs"][1]
        assert row["songs"][1]["tone_flg"] == [4] and row["songs"][1]["ng_cnt"] is None
        assert scores.current_for_profile(cur, run, "10000002") == {"found": False}
        with pytest.raises(ValueError):
            scores.load_current(cur, ref._replace(full_state="delta"))


def test_current_chart_samples_ignore_identity_multipliers_and_exclude_self(isolated):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from da2.runtime import run_id, session
    from da2.slim.repository import current_sources
    from taiko_store import PublicationStore
    from taiko_bot.portfolio.pg_cohort import chart_distribution, evidence
    from taiko_bot.recommendation_pilot.cohort_confidence_r19 import cohort_summary

    def save(number, *rows, source="wahlap", same=True, meta=None, matched=True):
        sid = str(10000000 + number)
        if (meta or {}).get("source", source) == "hiroba":
            sid = sid.zfill(12)
        payload = dict(profile=dict(userid=sid if same else ID), achievement={}, songs=rows,
                       _meta=meta or dict(source=source, source_account=sid, full=True))
        with PublicationStore(isolated, sid).exclusive() as store:
            store.commit({"current": json.dumps(payload).encode()})
        with session("score") as cur:
            run = run_id()
            doc = current_sources(cur, [sid])[sid]
            partition = "score/" + sha256(sid.encode()).hexdigest()
            measurement = json.dumps(dict(rating=10, bxx=dict(source=doc.digest if matched else "0" * 64)))
            cur.execute("""INSERT INTO score.daily_measurement(run_id,partition_key,source_id,namespace,day,payload)
                VALUES(%s,%s,%s,'v1-top20',DATE '2025-01-01',%s)""", (run, partition, sid, measurement))

    def row(score, **extra):
        return dict(dict(song_no=10, level=4, stage_cnt=1, highscore_mode=0, clear_cnt=0, full_combo_cnt=0,
                         dondaful_combo_cnt=0, high_score=score), **extra)

    # 1..6 official PBs. The first is the subject. A different course cannot change this chart.
    for n in range(1, 7):
        save(n, row(n * 100000, clear_cnt=1), row(950000, level=3))
    save(7, row(800000, stage_cnt=0, _hiroba_crown="gold"), source="hiroba")
    save(8, row(850000, stage_cnt=0, _hiroba_crown="dondaful"), meta=dict(source="hiroba"), matched=False)
    save(9, row(0, full_combo_cnt=1))
    save(10, row(930000, stage_cnt=0, good_cnt=100))
    save(11, row(990000, _manual_override=True))
    save(12, row(950000, highscore_mode=1))
    save(13, row(950000), source="manual")
    save(14, row(950000), source="merged-bind")
    save(15, row(950000), same=False)
    save(16, row(950000), row(940000))
    save(17, row(986000), row(900000, level=3))
    with session("score") as cur:
        cur.execute("""INSERT INTO score.web_song_locks VALUES
            (%s,'runtime',nextval('score.song_lock_id_seq'),42,'10000017',10,4,1,now(),now())""", (run_id(),))
    ref = chart_distribution(10, 4, rating_center=10, owner_id=ID)
    assert ref["counts"] == {"played": 8, "clear": 8, "fullCombo": 3, "dondafulCombo": 1}
    assert ref["overall"]["distinctPlayerCount"] == 7 and ref["overall"]["q50"] == 500000
    assert ref["conditioned"]["distinctPlayerCount"] == 6
    assert ref["conditioned"]["q50"] == 400000
    assert ref["exclusions"] == dict(owner=1, unverifiedSource=3, editedOrConflicting=3,
                                     noVerifiedNormalPlay=2, noPositiveScore=1, noMatchingRating=1)
    assert sum(ref["exclusions"].values()) + ref["conditioned"]["distinctPlayerCount"] == 17
    assert chart_distribution(10, 3, rating_center=10)["counts"]["played"] == 7
    assert chart_distribution(10, 5, rating_center=10)["counts"]["played"] == 0
    chart = SimpleNamespace(chart_id="song:10:course:4", course=4, current_pb=100000)
    version, refs = evidence([chart], ID, 10, datetime.now(timezone.utc))
    assert version.startswith("pg-current-pb-v1/") and ID not in json.dumps(refs)
    obs = refs[chart.chart_id]
    assert obs["playerCount"] == 6 and obs["q50"] == 400000 and obs["source"] == "local-userdata"
    assert cohort_summary(obs, chart.current_pb)["quality"] == "limited"
    # Both real members, including their other bindings, must not be peers of u0.
    _, merged = evidence([chart], "u0_onebot_v11_9", 10, datetime.now(timezone.utc),
                         members=[ID, "10000002"])
    assert merged[chart.chart_id]["playerCount"] == 5
    assert evidence([chart], ID, 13, datetime.now(timezone.utc))[1] == {}


def test_native_image_uses_committed_pair_and_rechecks_current_binding(isolated):
    from taiko_bot.runtime.player.center.native_wahlap_update import NativeWahlapDenied, update_native_wahlap
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from taiko_store.reader import read_current_json

    bind("upsert", "10000002", source="wahlap")
    bind("upsert", ID, source="wahlap")
    save_userdata(ID, example(500), source="wahlap")
    observed = []

    def acquire(identity, *, publication_store):
        save_userdata(identity, example(600), source="wahlap", publication_store=publication_store)
        return 0

    def render(identity, *, previous_userdata, current_userdata, show_all):
        def score(doc):
            return doc["songs"][0]["high_score"]

        # A new transaction can already read the update and change the selected
        # slot. Do not give the stale request an image after that change.
        published = read_current_json(isolated, str(identity))
        observed.append((score(previous_userdata), score(current_userdata), score(published)))
        bind("switch", 1)
        return b"captured"

    with pytest.raises(NativeWahlapDenied):
        update_native_wahlap(PRINCIPAL, ID, connection_factory=forbid, userdata_root=isolated,
                             include_image=True, sync=acquire, render=render)
    assert observed == [(500, 600, 600)]
    assert read_current_json(isolated, ID)["songs"][0]["high_score"] == 600


def test_first_sync_distinguishes_empty_inventory_from_deleted_or_historical_scores(isolated):
    from hashlib import sha256

    from da2.db import laboratory
    from da2.runtime import run_id

    def blocked(cur, sid):
        cur.execute("SELECT score.has_prior_score(%s)", (sid,))
        return cur.fetchone()[0]

    with laboratory() as conn, conn.cursor() as cur:
        run = run_id()
        for sid, files in (("70123456", {}), ("701234560001", {"history/old.json": []}),
                           ("70123457", {})):
            assert not blocked(cur, sid)
            prefix = (run, "runtime", sid)
            cur.execute("INSERT INTO score.source VALUES (%s,%s,%s,'manifest',false)", prefix)
            assert blocked(cur, sid)  # no evidence
            card = "70123456" if sid == "70123457" else sid
            body = json.dumps(["f" * 64, card, files, "withheld"]).encode()
            digest = sha256(body).hexdigest()
            cur.execute("INSERT INTO score.raw_record VALUES (%s,%s,%s,%s,%s,%s)",
                        (*prefix, digest, len(body), body))
            cur.execute("INSERT INTO score.source_gap VALUES (%s,%s,%s,'wave3_withheld',%s,NULL)",
                        (*prefix, digest))
            assert blocked(cur, sid) == (bool(files) or card != sid)
        empty = "70123456"
        cur.execute("INSERT INTO score.deleted_bundle VALUES (%s,'runtime','prior',%s,NULL,'manual')",
                    (run, empty))
        assert blocked(cur, empty)
        conn.rollback()


def test_hiroba_complete_snapshot_or_no_write(isolated, monkeypatch):
    from collections import Counter
    from da2.db import laboratory
    from da2 import hiroba
    from taiko_bot.runtime.player.center.hiroba import sync, cooldown
    from taiko_store import PublicationStore

    card = "100000008881"
    monkeypatch.setenv("TAIKO_MAKINA_STATE", str(isolated.parent / "proofs"))
    calls = Counter()
    route = "personal"
    fault = "timeout"
    count = 631
    points = 0
    from da2.slim.catalog import upsert

    with laboratory() as conn, conn.cursor() as cur:
        songs = [dict(id=i, song_name=f"QA-{i}", level_4=5, level_3=4 if i == 10 else 0)
                 for i in range(1, count + 1)]
        upsert(cur, songs, raw_songs=songs)
        conn.commit()

    class Upstream:
        token = "synthetic"
        timeout = 1

        def __init__(self, **kwargs):
            pass

        def login(self, *args, **kwargs):
            if route == "otp":
                raise sync.HirobaOtpRequired("synthetic challenge")

        def update_score(self):
            assert route == "personal"

        def fetch_mypage(self, *args):
            return f'<div id="mydon_area"><div class="detail"><p>{card}</p></div></div>'

        fetch_public_profile = fetch_mypage

        def fetch_public_score_list(self, identity, genre):
            assert identity == card
            return self.fetch_score_list(genre)

        def fetch_score_list(self, genre):
            calls[genre] += 1
            if genre == 3 and fault == "list":
                return ""
            crown = "played_2" if count else "none"
            return "".join(
                f'<li class="contentBox"><span class="songName">QA</span><div class="buttonList">'
                f'<a href="score_detail.php?song_no={i}&level=4&genre={genre}">'
                f'<img class="crown" src="crown_button_{crown}_640.png"></a></div></li>'
                for i in range(genre, (count or 8) + 1, 8)
            )

        def fetch_score_detail(self, song, level, **kwargs):
            assert bool(kwargs.get("other")) == (route != "personal")
            calls[song] += 1
            if song == "1":
                if fault == "timeout" or (fault == "recover" and calls[song] == 1):
                    raise TimeoutError()
                if fault == "empty":
                    return '<div id="content">指定されたページは存在しません</div>'
                if fault == "invalid":
                    return "<html>service unavailable</html>"
            status = '<div class="scoreDetailStatus"><img class="crown" src="crown_large_2_640.png"></div>'
            total = f'<div class="scoreDetailTable"><div class="high_score">{points if song == "1" else 800000}点</div></div>'
            if song != "1":
                return status + total
            section = ('<div class="section_lavel">区間</div><div class="section_crown"></div>'
                       '<div class="high_score">123450点</div>')
            sections = '<div class="scoreDetailTable">' + section * 5 + '</div>'
            return status + ("" if fault == "sections_only" else total) + sections

    monkeypatch.setattr(sync, "HirobaClient", Upstream)
    monkeypatch.setattr(sync, "login_hiroba_service_client", Upstream)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    monkeypatch.setattr(hiroba, "_authorization", lambda *args: ("authorized", None))
    monkeypatch.setattr(hiroba, "_decode", lambda *args: None if route == "public" else ("qa", "qa"))

    def run():
        calls.clear()
        return sync.sync_bound_hiroba_userdata(card, email=None if route == "public" else "qa",
                                               password="qa", request_delay=0)

    def snapshot():
        with laboratory() as conn, conn.cursor() as cur:
            cur.execute("""SELECT (SELECT count(*) FROM score.commit_record),
                        (SELECT count(*) FROM score.outbox), (SELECT count(*) FROM score.hiroba_receipt),
                        (SELECT count(*) FROM score.tombstone), (SELECT count(*) FROM growth.outbox),
                        (SELECT count(*) FROM da2_slim.score_snapshot),
                        (SELECT count(*) FROM da2_slim.chart_score)""")
            totals = cur.fetchone()
        with PublicationStore(isolated, card).shared() as store:
            view = store.reader()
            return view.document()["songs"], store.view(), view.history_names(), totals

    with pytest.raises(sync.IncompleteScores, match="未写入"):
        hiroba.synchronize(PRINCIPAL, card, isolated, True, False, False, None, None, None)
    with laboratory() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM score.head WHERE source_id=%s AND run_id=%s", (card, os.environ["TAIKO_DA2_RUN_ID"]))
        assert cur.fetchone() == (0,)
        cur.execute("SELECT count(*) FROM da2_slim.score_snapshot WHERE source_id=%s", (card,))
        assert cur.fetchone() == (0,)
    assert cooldown.peek_hiroba_sync_cooldown(card) is None

    fault = "recover"
    assert run() == card
    assert calls["1"] == 2 and calls["2"] == 1
    baseline = snapshot()
    assert len(baseline[0]) == 631 and baseline[0][0]["high_score"] == 0
    assert len(baseline[2]) == 1
    assert baseline[3][2] > 0
    cooldown.release_hiroba_sync_slot(card)
    points = 900000
    for route, fault in [("personal", "timeout"), ("public", "empty"), ("otp", "invalid"),
                         ("public", "list"), ("otp", "sections_only")]:
        with pytest.raises(sync.IncompleteScores, match="原成绩已保留"):
            run()
        assert calls[3 if fault == "list" else "1"] == 3
        assert calls["2"] == (0 if fault == "list" else 1)
        assert cooldown.peek_hiroba_sync_cooldown(card) is None
        assert snapshot() == baseline

    route, fault = "otp", None
    assert run() == card
    updated = snapshot()
    assert updated[0][0]["high_score"] == points and len(updated[2]) == 2
    assert updated[3][1] == baseline[3][1] + 1
    with pytest.raises(sync.HirobaError, match="小时"):
        run()
    assert snapshot() == updated
    card = "100000008882"
    count = 0
    assert run() == card and snapshot()[0] == []


def test_malformed_observations_preserve_the_last_receipt(isolated):
    from taiko_store import PublicationError, PublicationStore

    store = PublicationStore(isolated, ID)
    with store.exclusive():
        committed = store.commit({"current": canonical(example())})
    for raw in (b'null', b'{"songs":[],"songs":[]}', b'{"songs":[{"level":3,"level":4}]}',
                b'{"songs":[],"n":NaN}', b'{"songs":[],"n":1e999}', b'{"songs":[],"n":Infinity}'):
        with pytest.raises(PublicationError, match="Invalid score JSON"), store.exclusive():
            store.commit({"current": raw})
        with store.shared():
            assert store.reader().manifest == committed
            assert store.reader().current_raw() == canonical(example())


def test_identical_sparse_inputs_and_conflicting_rows_keep_their_lineage(isolated):
    from da2.runtime import session
    from taiko_bot.runtime.player.center.userdata_storage import save_userdata
    from taiko_store.reader import score_read_view

    ambiguous = sparse(700000)
    ambiguous["songs"][0].update(stage_cnt=3, option_flg=[1, 0], update_datetime="2027-01-04 10:00:00")
    ambiguous["songs"].append(dict(ambiguous["songs"][0], high_score=800000))
    for _ in range(2):
        save_userdata(ID, ambiguous, source="wahlap")
    with score_read_view(isolated, ID) as view:
        [row] = view.document()["songs"]
        assert row["high_score"] == 800000 and row["_duplicate_chart"] is True
        assert len(view.history_names()) == 1
        first = view.publication
    ambiguous["songs"][0]["stage_cnt"] += 1
    save_userdata(ID, ambiguous, source="wahlap")
    clean = {**ambiguous, "songs": [ambiguous["songs"][1]]}
    save_userdata(ID, clean, source="wahlap")
    with score_read_view(isolated, ID) as view:
        parent = view.parent(max_metadata_bytes=1 << 20)
        assert parent.document()["songs"] == ambiguous["songs"]
        assert not parent.manifest.get("partialCurrent")
        [name] = parent.history_names()
        assert parent.document("history/" + name)["songs"] == ambiguous["songs"]
        assert parent.parent(max_metadata_bytes=1 << 20).publication == first
        assert "_duplicate_chart" not in view.document()["songs"][0]
        assert len(view.history_names()) == 3
    for changes in ({"option_flg": [0, 1]}, {"update_datetime": "2027-01-04 11:00:00"},
                    {"stage_cnt": 0}, {"stage_cnt": False}):
        clean["songs"][0].update(changes)
        for _ in range(2):
            save_userdata(ID, clean, source="wahlap")
    save_userdata(ID, clean, source="hiroba")
    with session("score", readonly=True) as cur:
        cur.execute("""SELECT count(*) FROM da2_slim.score_snapshot WHERE source_id=%s
                       AND payload#>>'{origin,logical_name}'='current'""", (ID,))
        assert cur.fetchone() == (8,)


def test_prior_delta_never_presents_as_a_full_submission(isolated):
    from da2.runtime import session
    from da2.slim import repository as slim
    from taiko_store import PublicationStore

    store = PublicationStore(isolated, ID)
    original = {**example(100), "_meta": {"full": True, "source": "wahlap"}}
    with store.exclusive():
        first = store.commit({"current": canonical(original)})
    delta = {"song_no": 10, "level": 3, "high_score": 101}
    with session("score") as cur:
        second = slim.write_delta(cur, ID, request_key="independent-key", commit_id=uuid4().hex,
                                  sequence=2, parent=first["commitId"], expected_base=first["lastSnapshotKey"],
                                  rows=[delta])
        assert slim.state(cur, ID, include_history=False).manifest["partialCurrent"] is True
        assert slim.state(cur, ID).manifest == second
    with store.exclusive():
        assert store.reader().document()["songs"][0]["high_score"] == 101
        assert store.repository.full_submission(second["lastSnapshotKey"]) is None
        assert not store.repository.matches_checkpoint(
            second["lastSnapshotKey"], {"songs": [delta], "songs_removed": [], "_meta": {"full": False}})
        assert not store.repository.matches_checkpoint(first["lastSnapshotKey"], original)
        store.commit({"current": canonical(example(102))})
    with store.shared():
        parent = store.reader().parent(max_metadata_bytes=1 << 20)
        assert parent.manifest["partialCurrent"] is True
        assert parent.document() == {"songs": [delta], "songs_removed": [], "_meta": {"full": False}}
        prior = parent.parent(max_metadata_bytes=1 << 20)
        assert "partialCurrent" not in prior.manifest
        assert prior.document() == original and prior.current_raw() == snapshot_bytes(original)


def test_current_slim_alias_and_extension_projection(isolated):
    from da2.db import laboratory
    from da2.runtime import session
    from da2.slim import repository as scores
    from da2.slim.catalog import upsert
    from taiko_store import PublicationStore

    with laboratory() as conn, conn.cursor() as cur:
        catalog = [dict(id=10, song_name="Test", level_3=4, level_4=7, legacy_ids=[20])]
        upsert(cur, catalog, raw_songs=catalog, aliases={20: 10})
        conn.commit()
    doc = example()
    doc["profile"]["gameCostume"] = {"title": "達人"}
    doc["songs"] = [
        {"song_no": "00020", "level": 3, "high_score": 710000, "option_flg": [0, 1, 2, "03"]},
        {"song_no": 10, "level": 3, "high_score": 990000, "good_cnt": 123, "_manual_override": True},
        {"song_no": 20, "level": 4, "high_score": 930000, "tone_flg": [4], "ng_cnt": None},
    ]
    with PublicationStore(isolated, ID).exclusive() as store:
        old = store.commit({"current": canonical(example())})
        now = store.commit({"current": canonical(doc)})
    with session("score", readonly=True) as cur:
        refs = scores.current_sources(cur)
        assert refs == scores.current_sources(cur, [ID, ID, "10000002"])
        assert set(refs) == {ID}
        assert refs[ID].commit_id == now["commitId"] != old["commitId"]
        assert scores.current_for_profile(cur, ID, title_only=True)["title"] == "達人"
        row = scores.current_for_profile(cur, ID, song_no=20, aliases={20: 10})
        assert row["songNo"] == 10
        assert row["songs"] == [
            {**example()["songs"][0], **doc["songs"][1], "_duplicate_chart": True},
            {**example()["songs"][0], **doc["songs"][2], "song_no": 10},
        ]
        assert scores.current_for_profile(cur, "10000002") == {"found": False}
        cur.execute("SELECT payload->'data' FROM da2_slim.score_snapshot WHERE source_id=%s AND snapshot_key=%s",
                    (ID, now["lastSnapshotKey"]))
        assert cur.fetchone() == (doc,)


def test_hiroba_object_aliases_are_bound_to_the_named_publication_and_owner(isolated):
    from da2.db import laboratory
    from da2.slim.repository import names_object
    from taiko_store import PublicationStore

    # A sparse original, jsonb history and live projection have three names.
    # Deliberately reuse the transaction ID on another account.
    commit, other = uuid4().hex, "10000002"
    objects = {}
    for account, value in ((ID, 301), (other, 801)):
        body = dict(sparse(value), _meta=dict(full=True, source="hiroba", source_account=account))
        original = json.dumps(body, indent=2).encode()
        with PublicationStore(isolated, account).exclusive() as store:
            initial = store.commit({"current": original}, transaction_id=commit)
            next_head = store.commit({"current": canonical(example(value + 1))})
        names = (sha256(original).hexdigest(), sha256(snapshot_bytes(body)).hexdigest(),
                 initial["files"]["current"]["sha256"])
        assert len(set(names)) == 3 and initial["commitId"] == commit
        objects[account] = names
        with laboratory() as conn, conn.cursor() as cur:
            assert all(names_object(cur, account, commit, name) for name in names)
            assert not names_object(cur, account, commit, next_head["files"]["current"]["sha256"])
            assert not names_object(cur, account, next_head["commitId"], names[0])
            assert not names_object(cur, account, commit, {"sha256": names[0]})
            assert not names_object(cur, account, commit, "0" * 64)

    with laboratory() as conn, conn.cursor() as cur:
        assert not any(names_object(cur, ID, commit, name) for name in objects[other])
        assert not any(names_object(cur, other, commit, name) for name in objects[ID])
        # Real keys alone cannot legitimize a mismatched origin or child.
        for field in ("commit_id", "logical_name", "parent"):
            cur.execute("SAVEPOINT wrong_origin")
            cur.execute("""UPDATE da2_slim.score_snapshot
                SET payload=jsonb_set(payload,ARRAY['origin',%s],to_jsonb('bad'::text)) WHERE source_id=%s""",
                        (field, ID))
            assert cur.rowcount == 2
            hidden = (2,) if field == "parent" else (0, 1) if field == "commit_id" else (0, 1, 2)
            assert all(not names_object(cur, ID, commit, objects[ID][n]) for n in hidden)
            cur.execute("ROLLBACK TO SAVEPOINT wrong_origin")

    # Once its own child has ceased to be the head, the earlier live name
    # must still resolve on that exact child, through the archival path.
    with PublicationStore(isolated, ID).exclusive() as store:
        store.commit({"current": canonical(example(305))})
    with laboratory() as conn, conn.cursor() as cur:
        assert all(names_object(cur, ID, commit, name) for name in objects[ID])


def test_current_only_manifest_preserves_the_exact_live_header_without_visiting_history(isolated, monkeypatch):
    from da2.runtime import session
    from da2.slim import repository as slim
    from taiko_store import PublicationStore

    store = PublicationStore(isolated, ID)
    history = "history/data_20261214_111111_000002.json"
    with store.exclusive():
        store.commit({"current": canonical(example(801))})
        store.commit({"current": canonical(example(802)), history: canonical(example(801))})
    with session("score", readonly=True) as cur:
        full = slim.state(cur, ID)
        assert full.manifest["previousCommitId"] and set(full.manifest["files"]) == {"current", history}
        assert full.keys and set(full.keys) == {full.manifest["files"][history]["sha256"]}
        monkeypatch.setattr(slim, "_history_manifest", forbid)
        live = slim.state(cur, ID, include_history=False)
        expected = dict(full.manifest)
        for field in ("files", "fileMtimes", "fileCtimes"):
            expected[field] = {"current": expected[field]["current"]}
        assert live.manifest == expected
        assert live.document == full.document == example(802)
        assert live.raw == full.raw == canonical(example(802))
        assert not live.keys
        assert slim.state(cur, "10000002", include_history=False).manifest is None


def test_previous_projectors_conflicts_survive_a_live_current_only_view(isolated):
    from da2.db import laboratory
    from da2.slim import repository as slim
    from taiko_store import PublicationStore

    body = sparse(120)
    body["songs"].append(dict(song_no=" 0010 ", level=" 03 ", high_score=990000))
    with PublicationStore(isolated, ID).exclusive() as store:
        head = store.commit({"current": canonical(body)})
    with laboratory() as conn, conn.cursor() as cur:
        now = slim.state(cur, ID, include_history=False)
        assert not now.legacy_identity_rows
        assert now.document["songs"][0]["_duplicate_chart"] is True
        # Reproduce a v5 database where the raw snapshot still had both
        # observations and the chart projection retained just one.
        cur.execute("""UPDATE da2_slim.score_snapshot SET payload=payload #- '{origin,duplicates_checked}'
                       WHERE source_id=%s AND snapshot_key=%s""", (ID, head["lastSnapshotKey"]))
        assert cur.rowcount == 1
        cur.execute("""UPDATE da2_slim.chart_score SET extra=extra-'_duplicate_chart' WHERE source_id=%s""", (ID,))
        assert cur.rowcount == 1
        old = slim.state(cur, ID)
        for source in ("runtime", "legacy"):
            cur.execute("""UPDATE da2_slim.score_snapshot
                           SET payload=jsonb_set(payload,'{origin,source}',to_jsonb(%s::text))
                           WHERE source_id=%s AND snapshot_key=%s""", (source, ID, head["lastSnapshotKey"]))
            active = slim.state(cur, ID, include_history=False)
            assert active.legacy_identity_rows == ({"song_no": 10, "level": 3},) * 2
            assert (active.raw, active.manifest) == (old.raw, old.manifest)
            assert "_duplicate_chart" not in active.document["songs"][0]
        cur.execute("""UPDATE da2_slim.score_snapshot SET payload=payload #- '{data,songs,0}'
                       WHERE source_id=%s AND snapshot_key=%s""", (ID, head["lastSnapshotKey"]))
        with pytest.raises(slim.SlimConflict, match="invalid stored current observation"):
            slim.state(cur, ID, include_history=False)


def test_annual_history_batches_stay_in_captured_view(isolated, monkeypatch):
    from datetime import datetime, timedelta
    from taiko_store import PublicationError, PublicationStore
    from taiko_bot.runtime.player.center.b30_history import _history_snapshot_inputs
    from da2.slim import repository as slim

    start = datetime(2026, 1, 1)
    changes = {"current": canonical(example())}
    for i in range(131):
        name = (start + timedelta(minutes=i)).strftime("history/data_%Y%m%d_%H%M%S_000000.json")
        changes[name] = canonical(example(500 + i % 100))
    changes["history/data_27650101_000000_000000.json"] = canonical(example(9999))
    with PublicationStore(isolated, ID).exclusive() as store:
        store.commit(changes)
    with PublicationStore(isolated, ID).shared() as store:
        view = store.reader()
        expected = list(_history_snapshot_inputs(view))
        tokens = []
        token = slim.state_token

        def counted(*args):
            tokens.append(1)
            return token(*args)

        monkeypatch.setattr(slim, "state_token", counted)
        assert list(_history_snapshot_inputs(view, batch=True)) == expected
        assert len(expected) == 131 and len(tokens) == 1
        pending = view.history_documents(view.history_names())
        next(pending)
    with pytest.raises(PublicationError):
        next(pending)
