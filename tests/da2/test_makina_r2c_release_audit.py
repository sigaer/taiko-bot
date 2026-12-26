"""Cold publisher retry and cross-release delivery replay, without a live service.

Pytest covers the publisher with temporary unit files and no subprocesses.
Run this file as a script for the separate PG16 / SQLite application rehearsal.
Only a local, digest-checked staging directory may replace the source overlay.
This driver accepts no external database or service addresses.
"""
from argparse import ArgumentParser
import asyncio
from functools import partial
from hashlib import sha256
import importlib.util
import inspect
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PUBLISH = ROOT / "maintenance/da2/production/publish.py"
PRIOR = "b286a147b44833a66bcff796339accd512d03b22"
NOTICE = "真希奈正在维护，兑换与结算暂时关闭。更新后的成绩会在恢复后核对。"
PURCHASE = "makina 兑换 28"


def _load(name, script):
    spec = importlib.util.spec_from_file_location(name, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _forbid(*args, **kwargs):
    raise AssertionError("unexpected external operation")


def _publisher(tmp_path):
    calls = []
    edge = SimpleNamespace(BASE=None, SITES={}, NGINX=None, CONF=None, run=lambda *args: calls.append(args))
    with patch.dict(sys.modules, live_edge=edge), patch.object(sys, "path", list(sys.path)):
        publisher = _load("isolated_publisher", PUBLISH)
    system = tmp_path / "etc/systemd/system"
    (system / "taiko-da2@bot.service.d").mkdir(parents=True)
    publisher.sp = SimpleNamespace(run=_forbid)
    publisher.ROOT = tmp_path / "runtime"
    publisher.Path = lambda name: tmp_path / str(name).lstrip("/")
    render = publisher.unit_bytes
    publisher.unit_bytes = lambda name: render(name).replace(b"/opt/taiko-da2/runtime", str(publisher.ROOT).encode())
    return publisher, system, calls


def test_stopped_writers_recover_when_a_cold_retry_sees_identical_unit_files(tmp_path):
    publisher, system, calls = _publisher(tmp_path)

    def interrupt(*args):
        raise InterruptedError("stop after writing the units, before starting workers")

    with patch.dict(os.environ, TAIKO_DA2_COLD="1"):
        with patch.object(publisher, "renew_workers", interrupt):
            try:
                publisher.bot_units()
            except InterruptedError:
                pass
            else:
                raise AssertionError("publisher never reached the interruption")
        assert calls == [("systemctl", "daemon-reload")]
        calls.clear()
        before = {f: f.read_bytes() for f in system.rglob("*") if f.is_file()}
        assert before
        publisher.bot_units()
        assert before == {f: f.read_bytes() for f in system.rglob("*") if f.is_file()}
        assert ("systemctl", "start", "taiko-da2-internal.target") not in calls
        for unit in ("taiko-da2@worker", "taiko-da2@timer", "taiko-da2@sync", "taiko-da2@bot.service",
                     "taiko-da2-read.service", "taiko-da2-compute.service", "taiko-da2-account.service"):
            assert calls.index(("systemctl", "restart", unit)) < calls.index(("systemctl", "is-active", unit))
        # An ordinary warm, unchanged deployment should still leave healthy writers alone.
        calls.clear()
        os.environ["TAIKO_DA2_COLD"] = "0"
        publisher.bot_units()
        assert not any(command[1] == "restart" for command in calls)


def test_cold_retry_renews_only_an_active_makina_catalog_client(tmp_path):
    publisher, _, calls = _publisher(tmp_path)
    catalog = tmp_path / "makina/catalog.py"
    catalog.parent.mkdir()
    catalog.write_bytes(publisher.unit_bytes("makina/catalog.py"))
    service = "taiko-da2-makina.service"
    leases = "taiko-da2-makina-catalog@*.service"

    def status(command):
        assert command == ["systemctl", "is-active", "--quiet", service]
        calls.append(tuple(command))
        return SimpleNamespace(returncode=code)

    publisher.sp = SimpleNamespace(run=status)
    with patch.dict(os.environ, TAIKO_DA2_COLD="1"):
        # Unchanged artifact on retry. Starting a previously inactive
        # adapter is not a permitted side effect of renewing a client.
        for code in (3, 0, 3):
            calls.clear()
            publisher.bot_units()
            recorded = [cmd for cmd in calls if cmd[-1] in (service, leases)]
            expected = [("systemctl", "is-active", "--quiet", service)]
            if code == 0:
                expected += [("systemctl", "stop", service), ("systemctl", "stop", leases),
                             ("systemctl", "start", service)]
            assert recorded == expected
        calls.clear()
        os.environ["TAIKO_DA2_COLD"] = "0"
        publisher.bot_units()
        assert not any(cmd[-1] in (service, leases) for cmd in calls)


def _event(identifier, qq_kind):
    if qq_kind:
        cls = type(qq_kind, (SimpleNamespace,), {"__module__": "nonebot.adapters.qq.event"})
        return cls(group_openid="synthetic", id=str(identifier))
    cls = type("GroupMessageEvent", (SimpleNamespace,), {"__module__": "nonebot.adapters.onebot.v11.event"})
    return cls(group_id=90000, message_id=identifier)


def _receive(w, text, event_id, *, rendered=True, qq_kind="", timeout=False):
    from taiko_bot.makina import service
    from taiko_bot.makina.presentation.safety import check_visible

    sent = []
    w.now += 5
    options = {}
    parameters = inspect.signature(service.handle_text).parameters
    if "request_key" in parameters:
        from taiko_bot.makina.request_identity import platform_key
        event = _event(event_id, qq_kind)
        options["request_key"] = platform_key(event, w.fx.actor, text)
        assert options["request_key"]
        if "conversation" in parameters:
            from taiko_bot.makina.visits import conversation_key
            options["conversation"] = conversation_key(event, w.fx.actor)

    async def capture(body, verify, *, controls=()):
        if verify:
            verify()
        check_visible(body, controls)
        if timeout:
            raise TimeoutError("unknown delivery")
        sent.append((body, tuple(controls)))

    async def send_rendered(reply, verify):
        await capture(reply.text, verify, controls=reply.controls)

    assert asyncio.run(service.handle_text(
        w.fx.actor, text, w.fx.reader, w.engine, None if rendered else capture, clock=lambda: w.now,
        send_rendered=send_rendered if rendered else None, **options))
    assert len(sent) <= 1
    return sent


def _adapter_replay(w, event_time, *, restored):
    """Use the real old and restored matchers. One delivery times out before ACK."""
    from r2c_maintenance_routes import check
    from test_qq_route import InProcessBot, Message, PrivateMessageEvent, Rule, helpers
    from taiko_bot.makina import service
    from taiko_bot.runtime.player import makina as adapter

    attempts = []

    class Probe(InProcessBot):
        async def send(self, event, message, **kwargs):
            attempts.append(str(message))
            return await super().send(event, message, **kwargs)

    bot = Probe()
    matcher = adapter.install(SimpleNamespace(helpers=helpers, create_provider=lambda: w.fx.provider,
                                             feature_on=lambda _: Rule()))
    env = dict(TAIKO_CENTER_ROOT=str(w.fx.root), TAIKO_USERDATA_DIR=str(w.fx.userdata),
               TAIKO_R21_STATE=str(w.fx.batches), TAIKO_MAKINA_STATE=str(w.path.parent))

    async def scenario():
        for key in (302, 303):
            bot.fail = key == 303 and not restored
            event = PrivateMessageEvent(
                time=event_time, self_id=1, post_type="message", user_id=100000,
                message_type="private", sub_type="friend", message=Message(PURCHASE),
                message_id=key, raw_message=PURCHASE, font=0, sender={"user_id": 100000})
            state = {}
            assert await matcher.rule(bot, event, state)
            await matcher().run(bot, event, state)

    try:
        with patch.dict(os.environ, env), patch.object(
                adapter, "handle_text", partial(service.handle_text, clock=lambda: w.now)):
            asyncio.run(scenario())
    finally:
        matcher.destroy()
    assert attempts == ([] if restored else [NOTICE, NOTICE])
    assert bot.sent == ([] if restored else [NOTICE])
    check(w, PURCHASE, NOTICE, restored=restored)


def _rebind(w, postgres):
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding

    actor, player, source = w.fx.actor, w.fx.player, w.fx.source
    original = w.fx.provider.native_binding(actor).observation
    if postgres:
        mutate_bot_binding(actor, "remove", value=player, source=source, force_last=True, connection_factory=_forbid)
    else:
        w.fx.state.records = []
    assert _receive(w, "makina 结算", 110, rendered=False) == [(NOTICE, ())]
    # Even without a selected account the user was told that these actions
    # were not performed. A later grant must not authorize their replay.
    assert _receive(w, PURCHASE, 311) == [(NOTICE, ())]
    assert _receive(w, "makina 卸下称号", 312, qq_kind="GroupMessageCreateEvent") == [(NOTICE, ())]
    if postgres:
        mutate_bot_binding(actor, "upsert", value=player, source=source, connection_factory=_forbid)
    else:
        w.fx.state.records = [(2, actor, player, 1, 1, source, 0)]
    replacement = w.fx.provider.native_binding(actor).observation
    assert replacement != original
    return replacement


def _maintenance(w, state, postgres):
    from r2c_upgrade_journey import action, economy, play, query
    from taiko_bot.makina import service
    from taiko_bot.practice_status import closed, golden, label, reached
    # This handler normally imports the live NoneBot plugin at module import.
    with patch.dict(sys.modules, {"taiko_bot.runtime.player.entry": SimpleNamespace()}):
        from taiko_bot.runtime.player import unified_recommendation as sheets

    visits = query(w, "SELECT request_key FROM makina_visit ORDER BY request_key")
    assert visits and query(w, "SELECT player FROM player") == [(w.fx.player,)]
    for event_id, text in enumerate(("makina 卸下称号", "真希奈 帮助", "makina 确认分享", "makina 结算"), 101):
        assert _receive(w, text, event_id, rendered=False) == [(NOTICE, ())]
    # These were first seen *during* maintenance, with a preceding valid
    # quote still outstanding. Both transports may redeliver after recovery.
    assert _receive(w, PURCHASE, 300) == [(NOTICE, ())]
    # Only the first identifiable attempt gets a maintenance notice.
    # Repeating it cannot send a second one or authorize a transaction.
    assert _receive(w, PURCHASE, 300) == []
    assert _receive(w, PURCHASE, 301, qq_kind="GroupMessageCreateEvent") == [(NOTICE, ())]
    assert _receive(w, PURCHASE, 301, qq_kind="GroupAtMessageCreateEvent") == []
    state["adapter_time"] = w.now
    _adapter_replay(w, state["adapter_time"], restored=False)
    # The real delivery survives. Losing this grant before service resumes
    # must not issue the goal or apply its progress to a new binding.
    w.fx.offer([action(17)])
    w.deliver()
    args = w.fx.reader, w.fx.actor, w.fx.player, w.engine, w.now
    service.sync_sheet_delivery(*args)
    assert service.settle_for_sheet(*args) == frozenset()
    with w.fx.reader.grant(w.fx.actor) as grant:
        assert grant._batch.held_receipt()["growth"]
    play(w, {17: 951000})
    state["replacement"] = _rebind(w, postgres)
    assert _receive(w, PURCHASE, 100) == []
    # Replay the actual caller, including the score-only fallback if a
    # missing response would be interpreted as a successful performance.
    with patch.object(sheets, "_makina_reader", return_value=w.fx.reader), \
            patch.dict(os.environ, TAIKO_MAKINA_STATE=str(w.path.parent)):
        held = w.fx.store.held_sheet()
        facts, _ = sheets._held_progress(w.fx.actor, w.fx.player, w.fx.batches, w.fx.userdata, w.fx.songs, held)
        [card] = held["displayActions"]
        fact = facts[card["actionId"]]
        print("Rebound display", label(card, fact), flush=True)
        assert fact["state"] == "unknown" and fact["current"] is None and fact["score"] is None
        assert not reached(fact) and not golden(fact) and closed(card, fact) is None
    assert economy(w) == state["economy"]
    assert query(w, "SELECT player FROM player") == [(w.fx.player,)]
    assert query(w, "SELECT request_key FROM makina_visit ORDER BY request_key") == visits
    assert query(w, "SELECT item_id FROM equipped_title") == [tuple(row) for row in state["title"]]
    assert not query(w, "SELECT 1 FROM practice_event WHERE chart='song:17:course:4'")


def _read_as(stage, service):
    """Open a fresh, synthetic service login. No cached grants or admin sessions."""
    from da2.ops.access import BUDGET, Pool

    pool = Pool(service, 1, host=str(stage.SOCKET), port=stage.PORT, dbname=stage.DB,
                passfile=str(stage.WORK / "no-passfile"))
    try:
        with pool.connection(BUDGET[service][1][0]) as conn, conn, conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE da2_growth_app")
            cur.execute("SELECT set_config('taiko.run_id',%s,true)", (stage.RUN,))
            cur.execute("SELECT session_user,current_user,count(*) FROM growth.reward")
            login, role, count = cur.fetchone()
            assert (login, role) == ("taiko_" + service, "da2_growth_app")
            cur.execute("SELECT set_config('taiko.run_id',%s,true)", (stage.OTHER,))
            cur.execute("SELECT 1 FROM growth.player WHERE run_id=%s", (stage.OTHER,))
            assert not cur.fetchall()
            return count
    finally:
        pool.pool.closeall()


def _faults(version):
    yield ("DROP POLICY runtime ON growth.reward",
           "CREATE POLICY runtime ON growth.reward TO da2_growth_app USING (run_id=current_setting('taiko.run_id')::uuid)",
           "missing growth RLS or unexpected policy on reward")
    yield ("GRANT UPDATE, DELETE ON growth.reward TO da2_growth_app",
           "REVOKE UPDATE, DELETE ON growth.reward FROM da2_growth_app", "unexpected growth table grants on reward")
    yield ("GRANT da2_growth_app TO taiko_bot WITH INHERIT TRUE",
           "GRANT da2_growth_app TO taiko_bot WITH INHERIT FALSE", "unexpected growth role membership")
    yield ("GRANT UPDATE(digest) ON growth.outbox TO da2_growth_app",
           "REVOKE UPDATE(digest) ON growth.outbox FROM da2_growth_app", "unexpected growth ACL on column")
    for role in ("da2_growth_loader", "da2_score_app", "taiko_viewer"):
        reason = ("unexpected growth table grants on reward" if role == "da2_growth_loader"
                  else "unrelated roles have growth grants on reward")
        yield f"GRANT SELECT ON growth.reward TO {role}", f"REVOKE SELECT ON growth.reward FROM {role}", reason
    for role in ("da2_growth_loader", "da2_growth_owner"):
        yield f"ALTER ROLE {role} LOGIN", f"ALTER ROLE {role} NOLOGIN", "unexpected growth role attributes"
    for privilege, role, reason in (
        ("SELECT ON growth.reward", "da2_growth_app", "unexpected growth table grants on reward"),
        ("UPDATE(status) ON growth.outbox", "da2_growth_app", "unexpected growth ACL on column"),
        ("USAGE ON SEQUENCE growth.reward_id_seq", "da2_growth_app", "unexpected growth ACL on sequence reward_id_seq"),
        ("USAGE ON SCHEMA growth", "da2_growth_app", "unexpected growth schema privileges"),
        ("USAGE ON SCHEMA growth", "da2_growth_loader", "unexpected growth schema privileges"),
        ("CONNECT ON DATABASE da2_r2c_test", "taiko_bot", "unexpected service privileges"),
    ):
        yield f"REVOKE {privilege} FROM {role}", f"GRANT {privilege} TO {role}", reason
    if version >= 10:
        yield ("CREATE POLICY deferred_pause ON growth.makina_visit AS RESTRICTIVE TO da2_growth_app USING(false)",
               "DROP POLICY deferred_pause ON growth.makina_visit", "missing growth RLS or unexpected policy on makina_visit")


def _permissions(stage, pin, version):
    import psycopg2
    from pytest import raises
    from da2.ops import growth_upgrade as migration

    assert stage.TREE == ROOT and version in (5, 10, 11)
    previous = _load("da2.ops.legacy_growth_upgrade", stage.WORK / "legacy_growth_upgrade.py")
    previous.DDL = stage.WORK / "v10" / "growth.sql"
    previous.DATA = str(stage.SOCKET / "db")
    migration.DATA = str(stage.SOCKET / "db")
    good = stage.cli(migration, pin, "--dry-run")
    assert good["before"] == good["after"] == version
    prior = dict(good, target=10)
    if version <= 10:
        assert stage.cli(previous, pin, "--dry-run") == prior
    else:
        with raises(ValueError, match="unexpected growth schema history"):
            stage.cli(previous, pin, "--dry-run")
    for service in ("bot", "worker", "timer"):
        assert _read_as(stage, service) == 21
    for service in ("viewer", "sync"):
        with raises(psycopg2.errors.InsufficientPrivilege, match="set role"):
            _read_as(stage, service)
    # Use committed faults so the CLI and the service see the same broken
    # preconditions. They never share the administrator's transaction.
    with stage.admin() as conn:
        with conn, conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM growth.player WHERE run_id=%s", (stage.OTHER,))
            assert cur.fetchone() == (1,)
        for number, (fault, restore, reason) in enumerate(_faults(version), 1):
            with conn, conn.cursor() as cur:
                cur.execute(fault)
            try:
                if fault.startswith("DROP POLICY"):
                    assert _read_as(stage, "bot") == 0
                if fault.startswith("REVOKE CONNECT"):
                    with raises(psycopg2.OperationalError, match="permission denied for database"):
                        _read_as(stage, "bot")
                if fault.startswith("ALTER ROLE"):
                    with raises(ValueError, match="unexpected growth role attributes"):
                        stage.cli(previous, pin, "--dry-run")
                elif version == 11:
                    with raises(ValueError, match="unexpected growth schema history"):
                        stage.cli(previous, pin, "--dry-run")
                elif version == 10 and fault.startswith("GRANT da2_growth_app TO"):
                    # The old postflight also observed inherited access to
                    # the new tables. None of those tables existed on v5.
                    with raises(ValueError, match="unrelated roles have growth grants"):
                        stage.cli(previous, pin, "--dry-run")
                else:
                    assert stage.cli(previous, pin, "--dry-run") == prior, fault
                with raises(ValueError, match=reason):
                    stage.cli(migration, pin, "--dry-run")
            finally:
                with conn, conn.cursor() as cur:
                    cur.execute(restore)
            assert stage.cli(migration, pin, "--dry-run") == good
    assert _read_as(stage, "bot") == 21
    print("growth", version, "five logins, rejected and repaired", number, "permission faults", flush=True)
    if version < 11:
        tool, end = (previous, 10) if version == 5 else (migration, 11)
        assert stage.cli(tool, pin, "--apply") == dict(before=version, after=end, target=end, advanced=2, applied=True)


def _after_maintenance(w, state, paid, backend):
    from r2c_upgrade_journey import economy, query

    assert _receive(w, PURCHASE, 300) == []
    assert _receive(w, PURCHASE, 301, qq_kind="GroupAtMessageCreateEvent") == []
    assert _receive(w, "makina 卸下称号", 101) == []
    _adapter_replay(w, state["adapter_time"], restored=True)
    assert _receive(w, PURCHASE, 311) == []
    assert _receive(w, "makina 卸下称号", 312, qq_kind="GroupAtMessageCreateEvent") == []
    assert not query(w, paid)
    assert query(w, "SELECT item_id FROM equipped_title") == [tuple(row) for row in state["title"]]
    assert query(w, "SELECT item_id FROM equipped_item ORDER BY item_id") == [tuple(row) for row in state["wear"]]
    assert query(w, "SELECT memory_key,favorite_at FROM personal_memory WHERE favorite_at IS NOT NULL") == [
        tuple(row) for row in state["memory"]]
    assert economy(w) == state["economy"]
    print(backend, "after maintenance replays, net sand", economy(w)["assets"][-1], flush=True)
    # A new quote and a new confirmation still work once after recovery.
    assert _receive(w, "makina 商品 28", 400)
    assert _receive(w, PURCHASE, 500)
    assert _receive(w, PURCHASE, 500) == []
    assert query(w, paid) == [(800,)]
    assert economy(w)["assets"][-1] == state["economy"]["assets"][-1] - 800
    print(backend, "new explicit purchase paid once", flush=True)


def _maintenance_observation(tree):
    # Publishing scores remains available while the old engine is held.
    # A malformed counter must not become a valid receipt on resumption.
    from taiko_bot.runtime.player.center.hiroba import observation
    from taiko_bot.portfolio.outcomes import CUMULATIVE
    assert Path(observation.__file__).resolve().is_relative_to(tree)
    status = ('<div class="scoreDetailStatus"><img class="crown" src="crown_large_1_640.png">'
              '<img class="best_score_icon" src="best_score_rank_5_640.png"></div>')
    score = status + ''.join(f'<div class="{k}">{v}</div>' for k, v in (
        ('stage_cnt', '9回'), ('high_score', '900,000点'), ('clear_cnt', '5回'),
        ('full_combo_cnt', '0回'), ('dondaful_combo_cnt', '0回')))
    for html, certified in ((score, True), (score.replace('9回', '9点'), False)):
        detail, receipt = observation.parse_observed_detail(html, '9', 4, '2027-01-11T10:00:00+08:00')
        assert detail.stage_cnt == 9
        assert (set(receipt['required_counters']) == set(CUMULATIVE)) is certified


def _key(w, text, event_id):
    from taiko_bot.makina.request_identity import platform_key
    return platform_key(_event(event_id, ""), w.fx.actor, text)


def _unknown_messages(w, *, maintenance):
    """An expired read lease and an action with an unknown ACK are both old requests."""
    from pytest import raises
    from r2c_upgrade_journey import query

    for text, identifier, kind in (("makina 商品 2", 501, "action/"), ("makina 主页", 502, "request/")):
        if not maintenance:
            with raises(TimeoutError, match="unknown delivery"):
                _receive(w, text, identifier, timeout=True)
        request = _key(w, text, identifier)
        assert not query(w, "SELECT 1 FROM makina_visit WHERE request_key=?", request)
        assert query(w, "SELECT state FROM makina_send_intent WHERE event_key=?",
                     kind + sha256(request.encode()).hexdigest()) == [("unknown",)]
        if maintenance:
            assert _receive(w, text, identifier) == []


def _deferred(w):
    """A confirmed reply can outlive all the ordinary request reservations."""
    from r2c_upgrade_journey import query
    from taiko_bot.makina import delivery_retry, visits

    with patch.object(visits, "_insert", side_effect=TimeoutError("receipt unavailable")):
        assert _receive(w, "makina 结算", 503)
    w.now += visits.KEEP_INTENT + 1
    with w.engine.ledger.transaction() as tx:
        visits._expire(tx, w.fx.player, w.now)
    assert query(w, "SELECT event_key FROM makina_send_intent") == [
        (delivery_retry.receipt_key(_key(w, "makina 结算", 503)),)]


def _paid_replay(w, state, paid, backend, phase):
    from r2c_upgrade_journey import economy, query

    if phase == "recovered" and backend == "sqlite":
        w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
    delivered = "SELECT 1 FROM makina_visit WHERE request_key=?"
    pending = "SELECT 1 FROM makina_setting WHERE name LIKE ?"
    receipt = _key(w, "makina 结算", 503)
    assert query(w, paid) == [(800,)] and query(w, delivered, _key(w, PURCHASE, 500))
    assert not query(w, delivered, receipt) and query(w, pending, "visit.retry.%")
    assert _receive(w, PURCHASE, 500) == []
    assert _receive(w, "makina 结算", 503) == []
    assert bool(query(w, delivered, receipt)) == (phase == "recovered")
    assert bool(query(w, pending, "visit.retry.%")) == (phase == "paused")
    assert query(w, paid) == [(800,)] and economy(w) == state["economy"]
    print(backend, phase, "no new notices for the completed purchase or queued ACK", flush=True)


def _session(phase, backend, guarded):
    import r2c_upgrade_stage as stage

    pin = stage.verify_lab()
    if phase in ("rollback", "paused"):
        assert stage.TREE in (stage.WORK / "rollback", stage.WORK / "rollback/bot")
    else:
        assert stage.TREE == ROOT
    if phase == "permissions":
        assert guarded
        return _permissions(stage, pin, int(backend))
    assert backend in ("postgres", "sqlite")
    if backend == "postgres":
        stage.service(pin)
    from r2c_upgrade_journey import candidate, economy, execute, query, resume
    from taiko_bot.makina import service
    assert Path(service.__file__).resolve().is_relative_to(stage.TREE)
    path = stage.WORK / (backend + ".json")
    w, state = resume(stage.WORK / backend, path, phase, backend)
    paid = "SELECT price FROM purchase WHERE item_id='starlit_festival'"
    if phase == "candidate":
        candidate(w, state)
        assert not query(w, "SELECT 1 FROM purchase_quote")
        assert _receive(w, PURCHASE, 100)
        assert not query(w, "SELECT 1 FROM purchase_quote")
        assert not query(w, paid)
        if guarded:
            _unknown_messages(w, maintenance=False)
        assert _receive(w, "makina 商品 28", 200)
        assert query(w, "SELECT item_id,price FROM purchase_quote") == [("starlit_festival", 800)]
        assert _receive(w, PURCHASE, 100) == []
        assert not query(w, paid)
    elif phase == "rollback":
        response = _receive(w, PURCHASE, 100)
        if guarded:
            assert response == []
            _unknown_messages(w, maintenance=True)
            _maintenance_observation(stage.TREE)
            _maintenance(w, state, backend == "postgres")
        else:
            # Fixed negative control. This run MUST reproduce the previous
            # bug, on its own isolated database, with no release inputs.
            assert response and query(w, paid) == [(800,)]
            assert economy(w)["assets"][-1] == state["economy"]["assets"][-1] - 800
    elif phase == "restored":
        if guarded:
            if backend == "sqlite":
                w.fx.state.records = [(2, w.fx.actor, w.fx.player, 1, 1, w.fx.source, 0)]
            assert w.fx.provider.native_binding(w.fx.actor).observation == state["replacement"]
        assert _receive(w, PURCHASE, 100) == []
        execute(w, "settle")
        execute(w, "settle")
        assert economy(w) == state["economy"]
        assert query(w, paid) == ([] if guarded else [(800,)])
        if guarded:
            assert not query(w, "SELECT 1 FROM practice_event WHERE chart='song:17:course:4'")
            assert not any(json.loads(spec)["chart"] == "song:17:course:4"
                           for spec, in query(w, "SELECT spec FROM practice_target"))
            _after_maintenance(w, state, paid, backend)
            _deferred(w)
    elif phase in ("paused", "recovered") and guarded:
        _paid_replay(w, state, paid, backend, phase)
    else:
        raise ValueError("unexpected audit stage")
    state.update(time=w.now, rows=w.rows, head=w.fx.publication["commitId"], economy=economy(w))
    path.write_text(json.dumps(state))
    print(backend, phase, "guard" if guarded else "control", "net sand", state["economy"]["assets"][-1],
          "item 28", query(w, paid), flush=True)


def _fallback(lab, work, old, guarded, package):
    from maintenance.da2 import makina_rollback as rollback

    if guarded:
        (work / "legacy_growth_upgrade.py").write_bytes(rollback.git(PRIOR, "da2/ops/growth_upgrade.py"))
        (work / "v10").mkdir()
        for name in ["growth.sql", *(f"growth_{i:03}.sql" for i in range(3, 11))]:
            original = rollback.git(PRIOR, "da2/sql/" + name)
            assert original == (ROOT / "da2/sql" / name).read_bytes()
            (work / "v10" / name).write_bytes(original)
        assert rollback.git(PRIOR, "da2/sql/foundation.sql") == (ROOT / "da2/sql/foundation.sql").read_bytes()
        if package:
            return lab.guarded(package, work, old)
        builder = rollback
    else:
        generator = work / "old_overlay.py"
        generator.write_bytes(rollback.git(PRIOR, "maintenance/da2/makina_rollback.py"))
        builder = _load("legacy_overlay", generator)
        builder.ROOT = ROOT
    files, blob = builder.patch()
    if not guarded:
        assert builder.digest(blob) == "6567d826e7e39c58b93c828f9545b3a722d1c5b57eeeadb6eff3bc02d4e8ba41"
    print("Main source + pinned overlay", builder.digest(blob), flush=True)
    fallback = work / "rollback"
    shutil.copytree(old, fallback)
    for name, data in files.items():
        target = fallback / name
        assert target.resolve().is_relative_to(fallback) and not target.is_symlink()
        assert target.is_file() == (not guarded or name not in rollback.ADDITIONS)
        target.write_bytes(data)
    return fallback


def _scenario(lab, guarded, package):
    from taiko_bot.makina.release_calendar import ANCHOR

    with lab.cluster() as (work, pg, tools):
        old = work / "main"
        lab.export_main(old, lab.MAIN)
        fallback = _fallback(lab, work, old, guarded, package)
        env = lab.environment(work, pg, tools, ANCHOR)
        lab.run(sys.executable, "-IB", lab.STAGE, "init", env=env, cwd=old)
        for backend in ("postgres", "sqlite"):
            lab.run(sys.executable, "-IB", lab.STAGE, "journey", "baseline", backend, env=env, cwd=old)
        if guarded:
            # An actual upgrade with each tool, then the current postflight.
            for version in ("5", "10", "11"):
                lab.run(sys.executable, "-IB", __file__, "permissions", version, "1", env=env, cwd=ROOT)
            lab.run(sys.executable, "-IB", lab.STAGE, "upgrade", "restored", env=env, cwd=ROOT)
        else:
            lab.run(sys.executable, "-IB", lab.STAGE, "upgrade", "candidate", env=env, cwd=ROOT)
        phases = [("candidate", ROOT), ("rollback", fallback), ("restored", ROOT)]
        if guarded:
            phases.extend([("paused", fallback), ("recovered", ROOT)])
        for phase, tree in phases:
            for backend in ("postgres", "sqlite"):
                lab.run(sys.executable, "-IB", __file__, phase, backend, str(int(guarded)), env=env, cwd=tree)
    assert not work.exists() and not Path(pg).exists()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("audit requires enabled assertions")
    sys.path.insert(0, str(HERE))
    if len(sys.argv) == 4 and sys.argv[1] in {"candidate", "rollback", "restored", "permissions", "paused", "recovered"}:
        phase, backend, guarded = sys.argv[1:]
        _session(phase, backend, bool(int(guarded)))
    else:
        import r2c_upgrade as lab
        parser = ArgumentParser(allow_abbrev=False)
        parser.add_argument("--guarded", type=Path, help="private staging directory under /var/tmp")
        args = parser.parse_args()
        lab.isolate()
        sys.path.insert(0, str(ROOT))
        with TemporaryDirectory() as folder:
            test_stopped_writers_recover_when_a_cold_retry_sees_identical_unit_files(Path(folder) / "writers")
            test_cold_retry_renews_only_an_active_makina_catalog_client(Path(folder) / "adapter")
        for protected in (False, True):
            _scenario(lab, protected, args.guarded)
        print("PASS. Cold retry, negative control and protected replay. Both lab clusters removed.")
