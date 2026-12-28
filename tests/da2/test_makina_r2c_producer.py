"""Synthetic HTTP responses through the native writers, SLIM leases and growth ledger."""

from datetime import datetime
from functools import partial
import json
import logging
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from test_growth_postgres import _reject_legacy, db, execute  # noqa: F401


pytestmark = [pytest.mark.usefixtures("score_contracts", "empty_score_database"), pytest.mark.skipif(
    not os.getenv("DA2_TEST_SOCKET"), reason="requires private DA2 test cluster")]
ZONE = ZoneInfo("Asia/Shanghai")


def local(stamp):
    return datetime.fromtimestamp(stamp, ZONE).replace(tzinfo=None)


@pytest.fixture
def player(db, monkeypatch, tmp_path, caplog):  # noqa: F811
    """Use an empty source. Even the first score must go through its own native writer."""
    import pymysql
    import requests
    from da2.catalog import FILES, seed

    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "packages/taiko-application/src"))
    monkeypatch.syspath_prepend(str(root / "tests/makina"))
    for key in ("TAIKO_RUNTIME_ROOT", "TAIKO_CENTER_ROOT"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setenv("TAIKO_RUNTIME_ENV_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("TAIKO_USERDATA_DIR", str(tmp_path / "userdata"))
    monkeypatch.setenv("TAIKO_MAKINA_STATE", str(tmp_path / "makina"))
    monkeypatch.setattr(pymysql, "connect", _reject_legacy)
    monkeypatch.setattr(sqlite3, "connect", _reject_legacy)
    monkeypatch.setattr(requests.Session, "request", _reject_legacy)

    from test_native import merged_song
    from taiko_bot.makina.engine import GrowthEngine
    from taiko_bot.makina.native import NativeReader
    from taiko_bot.makina.release_calendar import ANCHOR
    from taiko_bot.runtime.player.center import userdata_storage
    from taiko_bot.runtime.player.center.binding_snapshot import native_binding
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding

    conn, run = db
    raw = [dict(id=n, song_name=f"练习曲 {n}", shelf_status=0, level_1=2, level_2=4, level_3=5,
                level_4=7, level_5=9, max_combo=[100, 200, 300, 400, 500]) for n in range(1, 9)]
    catalog = json.dumps([merged_song(row) for row in raw]).encode()
    constants = ("id,title,difficulty,totalNotes,sub_constant_1,main_constant,sub_constant_2,"
                 "stamina,handspeed,burst,complex,rhythm\n" + "".join(
                     f"{i},QA,oni,400,6.0,6.5,7.0,6.1,6.2,6.3,6.4,6.5\n" for i in range(1, 9)))
    ratings = b'{"songs":{"1":{"title":"QA"}},"const_table":{"const_to_score":{"1.0":0.1}}}'
    seed(conn, run, dict(zip(FILES, (catalog, json.dumps(raw).encode(), ratings, b"[]", constants.encode()),
                             strict=True)))
    monkeypatch.setenv("TAIKO_DA2_RUN_ID", run)
    provider = SimpleNamespace(native_binding=partial(native_binding, _reject_legacy))
    userdata, state = tmp_path / "userdata", tmp_path / "makina"
    reader = NativeReader(provider, userdata, tmp_path / "songs", tmp_path / "batches", state)

    def start(source):
        fx = SimpleNamespace(actor="onebot_v11:100000", reader=reader, userdata=userdata,
                             player="100000008881" if source == "hiroba" else "10001")
        mutate_bot_binding(fx.actor, "upsert", value=fx.player, source=source, connection_factory=_reject_legacy)
        w = SimpleNamespace(fx=fx, engine=GrowthEngine(state / "growth.sqlite3"), now=ANCHOR + 7200)
        monkeypatch.setattr(userdata_storage, "datetime", SimpleNamespace(now=lambda: local(w.now - 1)))
        return w

    yield start
    assert not [r.getMessage() for r in caplog.get_records("call") if r.levelno >= logging.ERROR]
    assert not any(p.exists() for p in (userdata, state, tmp_path / "batches"))


def rows(w, sql):
    with w.engine.ledger.snapshot() as tx:
        return [tuple(row) for row in tx.execute(sql)]


def verify(w, expected):
    from taiko_bot.makina.progress_index import audit

    assert execute(w, verb="settle", page_name="结算")["settled"] == expected
    assert execute(w, verb="settle", page_name="结算")["settled"] == 0
    with w.engine.ledger.snapshot() as tx:
        assert not tx.execute("SELECT id FROM practice_target").fetchone()
        assert not tx.execute("SELECT id FROM reward WHERE kind='GoalReward'").fetchone()
        for target, spec in tx.execute("SELECT target_id,spec FROM practice_event"):
            assert target is None and json.loads(spec)["origin"] == "self"
        assert audit(tx, w.fx.player, w.engine.rules, deep=True)


def lock(w, song, course):
    from da2.runtime import run_id, session

    with session("score") as cur:
        cur.execute("""INSERT INTO score.web_song_locks VALUES(
            %s,'runtime',nextval('score.song_lock_id_seq'),42,%s,%s,%s,1,now(),now())""",
                    (run_id(), w.fx.player, song, course))


def detail(plays, score=820000, rank=4, fc=0):
    return (
        f'<div class="scoreDetailStatus"><img class="crown" src="crown_large_{1 + fc}_640.png">'
        f'<img class="best_score_icon" src="best_score_rank_{rank}_640.png"></div>'
        f'<div class="scoreDetailTable"><div class="high_score">{score:,}点</div>'
        f'<div class="stage_cnt">{plays}回</div><div class="clear_cnt">4回</div>'
        f'<div class="full_combo_cnt">{fc}回</div><div class="dondafull_combo_cnt">0回</div></div>'
        '<div class="scoreDetailTable"><div class="section_lavel">区間</div>'
        '<div class="section_crown"></div><div class="high_score">123,450点</div></div>'
    )


@pytest.fixture
def hiroba_pull(player, monkeypatch):
    from da2 import hiroba
    from taiko_bot.runtime.player.center.hiroba import cooldown, normalize, observation, sync

    w = player("hiroba")
    pages = {}

    class Public:
        token = "synthetic"
        timeout = 1

        def __init__(self, **kwargs):
            pass

        def fetch_public_profile(self, identity):
            assert identity == w.fx.player
            return f'<div id="mydon_area"><div class="detail"><p>{identity}</p></div></div>'

        def fetch_public_score_list(self, identity, genre):
            assert identity == w.fx.player
            courses = [course for n, course in pages if n == genre]
            kind = "played_1" if courses else "none"
            links = "".join(f'<a href="score_detail.php?song_no={genre}&level={level}&genre={genre}">'
                            f'<img class="crown" src="crown_button_{kind}_640.png"></a>' for level in courses or [4])
            return (f'<li class="contentBox"><span class="songName">练习曲 {genre}</span>'
                    f'<div class="buttonList">{links}</div></li>')

        def fetch_score_detail(self, song, level, *, taiko_no, other, mode):
            assert (taiko_no, other, mode) == (w.fx.player, True, 0)
            return pages[int(song), level]

    # There are no credentials in the lab. Keep the real binding and EX rechecks.
    monkeypatch.setattr(hiroba, "_envelope", lambda *_: None)
    monkeypatch.setattr(sync, "login_hiroba_service_client", Public)
    monkeypatch.setattr(sync, "HirobaClient", Public)
    monkeypatch.delenv("HIROBA_SYNC_LEVELS", raising=False)
    monkeypatch.setattr(normalize, "datetime", SimpleNamespace(now=lambda: local(w.now - 2)))
    monkeypatch.setattr(observation, "datetime", SimpleNamespace(now=lambda: datetime.fromtimestamp(w.start, ZONE)))

    def pull(documents, *, start=None, stage_only=False):
        pages.clear()
        pages.update({(key, 4) if isinstance(key, int) else key: html for key, html in documents.items()})
        w.start = w.now - 20 if start is None else start
        if stage_only:
            return
        sync_now = partial(sync.sync_bound_hiroba_userdata, max_workers=1, request_delay=0)
        result = hiroba.synchronize(w.fx.actor, w.fx.player, w.fx.userdata, True, False, False, None, sync_now, None)
        assert result["ok"]
        cooldown.release_hiroba_sync_slot(w.fx.player)
        with w.fx.reader.grant(w.fx.actor) as g:
            assert g.lineage == ("hiroba", w.fx.player, ())
            assert g.current["_meta"]["synced_at"] == local(w.now - 1).isoformat()
            assert all("required_counters" not in row for row in g.current["songs"])
            return g.publication_id, g.chart_proofs

    return w, pull


def test_hiroba_missing_duplicate_and_locked_charts_never_borrow_a_receipt(hiroba_pull):
    from taiko_bot.makina.release_calendar import ANCHOR
    from taiko_bot.portfolio.outcomes import CUMULATIVE

    w, pull = hiroba_pull
    charts = {i: f"song:{i}:course:4" for i in range(1, 9)}
    first, proofs = pull(dict.fromkeys(charts, detail(8)))
    assert set(proofs) == set(charts.values())
    assert all(set(p["required_counters"]) == set(CUMULATIVE) for p in proofs.values())
    lower = w.start
    verify(w, 0)
    lock(w, 8, 4)
    w.now += 7200
    raw = detail(9)
    zero = '<div class="full_combo_cnt">0回</div>'
    df = '<div class="dondafull_combo_cnt">0回</div>'
    current, proofs = pull({
        1: detail(9, 905000, 5, 1),
        2: raw.replace(zero, ""),
        3: raw.replace(zero, zero * 2),
        4: raw.replace("0回", "--"),
        5: raw.replace(df, df + '<div class="dondaful_combo_cnt">0回</div>'),
        6: raw.replace("best_score_icon", "missing_badge"),
        7: raw.replace("点", "").replace("回", ""),
        8: raw,
    })
    assert charts[8] not in proofs
    for i, field in ((2, "full_combo_cnt"), (3, "full_combo_cnt"), (4, "full_combo_cnt"),
                     (5, "dondaful_combo_cnt"), (6, "best_score_rank")):
        assert field not in proofs[charts[i]]["required_counters"]
    with w.fx.reader.grant(w.fx.actor) as g:
        assert {r["song_no"]: r["stage_cnt"] for r in g.current["songs"]} == {**dict.fromkeys(charts, 9), 8: 8}
    verify(w, 2)
    events = rows(w, "SELECT chart,kind,occurred_at,interval_start,interval_end,reward_week,detail "
                     "FROM practice_event ORDER BY id")
    assert [(c, k) for c, k, *_ in events] == [
        (charts[1], kind) for kind in ("play", "growth-pb", "growth-flag", "growth-crown")] + [(charts[7], "play")]
    for _, _, exact, start, end, week, body in events:
        assert (exact, start, end, week) == (None, lower, w.now - 1, ANCHOR)
        evidence = json.loads(body)
        assert (evidence["previous"], evidence["publication"]) == (first, current)
    assert rows(w, "SELECT chart FROM weekly_reward_opportunity ORDER BY chart") == [(charts[1],), (charts[7],)]


@pytest.mark.parametrize("stage,count", [
    ('<div class="stage_cnt">9点</div><div class="clear_cnt">8回</div>', 9),
    ('<div class="stage_cnt clear_cnt">9回</div>', 9),
    ('<div class="stage_cnt"><span class="clear_cnt">9回</span></div>', 9),
    ('<div class="stage_cnt"><span>8</span><span>9回</span></div><div class="clear_cnt">8回</div>', 89),
], ids=["points-not-attempts", "shared-node", "nested-node", "joined-numbers"])
def test_hiroba_ambiguous_attempts_cannot_pay_either_endpoint(hiroba_pull, stage, count):
    w, pull = hiroba_pull
    chart = "song:1:course:4"
    pull({1: detail(8).replace("4回", "8回")})
    verify(w, 0)
    w.now += 7200
    raw = detail(9, 880000)
    _, proofs = pull({1: raw.replace('<div class="stage_cnt">9回</div><div class="clear_cnt">4回</div>', stage)})
    # Retain the ordinary scraper's score. The private receipt must withhold
    # the ambiguous counter, both now and as the next update's starting point.
    with w.fx.reader.grant(w.fx.actor) as g:
        [row] = g.current["songs"]
        assert (row["stage_cnt"], row["high_score"]) == (count, 880000)
    verify(w, 0)
    assert "stage_cnt" not in proofs[chart]["required_counters"]
    w.now += 7200
    baseline, _ = pull({1: detail(10, 890000).replace("4回", "9回")})
    verify(w, 0)
    assert not rows(w, "SELECT id FROM practice_event")
    assert not rows(w, "SELECT slot FROM weekly_reward_opportunity")
    assert not rows(w, "SELECT id FROM reward")
    w.now += 7200
    current, _ = pull({1: detail(11, 910000).replace("4回", "9回")})
    verify(w, 1)
    assert rows(w, "SELECT kind,publication FROM practice_event ORDER BY id") == [
        ("play", current), ("growth-pb", current)]
    assert rows(w, "SELECT chart,slot,growth FROM weekly_reward_opportunity") == [(chart, 1, 8)]
    assert all(json.loads(body)["previous"] == baseline for body, in rows(w, "SELECT detail FROM practice_event"))


def test_hiroba_invalid_values_cannot_raise_or_erase_a_known_counter_floor(hiroba_pull):
    w, pull = hiroba_pull
    pull({1: detail(12), 2: detail(12)})
    verify(w, 0)
    # The ordinary page parser sees 89 attempts and a rainbow badge respectively.
    # Neither can replace an explicit, previously witnessed lower bound.
    w.now += 7200
    _, proofs = pull({
        1: detail(9).replace("9回", "<span>8</span><span>9回</span>"),
        2: detail(9, rank=8).replace('src="best_score_rank_', 'src="placeholder.png?best_score_rank_'),
    })
    assert "stage_cnt" not in proofs["song:1:course:4"]["required_counters"]
    assert "best_score_rank" not in proofs["song:2:course:4"]["required_counters"]
    for count in (10, 11, 12):
        w.now += 7200
        baseline, _ = pull({1: detail(count), 2: detail(count)})
    verify(w, 0)
    assert not rows(w, "SELECT id FROM practice_event")
    assert not rows(w, "SELECT slot FROM weekly_reward_opportunity")
    w.now += 7200
    pull({1: detail(13), 2: detail(13)})
    verify(w, 2)
    events = rows(w, "SELECT chart,kind,detail FROM practice_event ORDER BY chart")
    assert [(chart, kind) for chart, kind, _ in events] == [
        ("song:1:course:4", "play"), ("song:2:course:4", "play")]
    assert all(json.loads(body)["previous"] == baseline for _, _, body in events)


def test_hiroba_missing_receipt_still_contradicts_restored_counts(hiroba_pull, monkeypatch):
    w, pull = hiroba_pull
    pull({1: detail(8)})
    verify(w, 0)
    w.now += 7200
    # A complete ordinary score with the private collector disabled supplies
    # no attendance evidence. Its 12 plays still contradict a later 10 -> 11.
    with monkeypatch.context() as off:
        off.delenv("TAIKO_MAKINA_STATE")
        _, proofs = pull({1: detail(12)})
        assert not proofs
    verify(w, 0)
    for count in (10, 11, 12):
        w.now += 7200
        baseline, _ = pull({1: detail(count)})
    verify(w, 0)
    assert not rows(w, "SELECT id FROM practice_event")
    assert not rows(w, "SELECT slot FROM weekly_reward_opportunity")
    w.now += 7200
    pull({1: detail(13)})
    verify(w, 1)
    [(kind, body)] = rows(w, "SELECT kind,detail FROM practice_event")
    assert kind == "play" and json.loads(body)["previous"] == baseline
    assert rows(w, "SELECT slot,growth FROM weekly_reward_opportunity") == [(1, 8)]


def test_hiroba_filtered_courses_need_two_fresh_receipts(hiroba_pull, monkeypatch):
    w, pull = hiroba_pull
    hard, oni, edit = ("song:1:course:" + n for n in "345")

    def sync(count):
        chart = detail(count).replace("820,000点", "<span>820,</span><span>000</span><span>点</span>")
        _, proofs = pull({(1, 3): chart, (1, 4): chart, (1, 5): chart})
        return set(proofs)

    assert sync(8) == {oni, edit}
    verify(w, 0)
    monkeypatch.setenv("HIROBA_SYNC_LEVELS", "all")
    w.now += 7200
    assert sync(9) == {hard, oni, edit}
    verify(w, 2)
    assert rows(w, "SELECT chart FROM practice_event ORDER BY chart") == [(oni,), (edit,)]
    w.now += 7200
    assert sync(10) == {hard, oni, edit}
    verify(w, 3)
    assert rows(w, "SELECT chart,slot FROM weekly_reward_opportunity ORDER BY slot") == [
        (oni, 1), (edit, 2), (hard, 3)]


def test_hiroba_refresh_needs_a_new_capture_and_a_bounded_week(hiroba_pull):
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK
    from taiko_bot.runtime.player.center.hiroba.completeness import IncompleteScores

    w, pull = hiroba_pull
    w.now = ANCHOR + WEEK - 6 * 3600
    first, _ = pull({1: detail(8)})
    verify(w, 0)
    prior_sync = w.now - 1
    w.now += 7200
    with pytest.raises(IncompleteScores):
        pull({1: detail(9).replace('<div class="high_score">820,000点</div>', "")})
    with w.fx.reader.grant(w.fx.actor) as g:
        assert g.publication_id == first
    pull({1: detail(9)}, start=prior_sync)
    verify(w, 0)
    w.now += 7200
    pull({1: detail(9)})
    verify(w, 0)
    lower = w.start
    w.now += 4 * 3600
    cross, _ = pull({1: detail(10, 855000)})
    verify(w, 1)
    assert rows(w, "SELECT kind,publication,occurred_at,interval_start,interval_end,reward_week "
                   "FROM practice_event ORDER BY id") == [
        (kind, cross, None, lower, w.now - 1, None) for kind in ("play", "growth-pb")]
    assert not rows(w, "SELECT slot FROM weekly_reward_opportunity")
    w.now += 7200
    pull({1: detail(11, 855000)})
    verify(w, 1)
    assert rows(w, "SELECT week,slot,growth FROM weekly_reward_opportunity") == [(ANCHOR + WEEK, 1, 8)]


@pytest.fixture
def wahlap_pull(player, monkeypatch):
    from requests import Response
    from da2 import wahlap
    from taiko_bot.runtime.player.center import update_user
    from taiko_bot.runtime.player.center.native_wahlap_update import update_native_wahlap

    w = player("wahlap")
    card = w.fx.player
    responses = {}

    def respond(url, **kwargs):
        assert kwargs["headers"]["Authorization"] == "synthetic"
        endpoint = url.partition("/api/")[2]
        response = Response()
        response.status_code = 200
        response.encoding = "utf-8"
        response._content = json.dumps(responses[endpoint], ensure_ascii=False).encode()
        return response

    # Stand in for the credential service and HTTP responses only. fetch()
    # still performs all four requests and parses/validates the returned bodies.
    monkeypatch.setattr(wahlap, "fetch_for_bot", lambda identity: wahlap.fetch(identity, "synthetic"))
    monkeypatch.setattr(update_user, "requests", SimpleNamespace(post=respond, get=respond))

    def pull(scores, *, owner=card, stage_only=False):
        responses.update({
            "user/all/songs": dict(message="ok", data=dict(playedRecords=dict(userid=owner, scoreInfo=scores))),
            "user/search/player": dict(data=dict(players=[dict(userid="10002"), dict(userid=card, name="QA")])),
            f"game/player/achievement/{card}": dict(data={}),
            f"game/dojo/score/{card}": dict(scores=[]),
        })
        if stage_only:
            return
        result = update_native_wahlap(w.fx.actor, card, connection_factory=_reject_legacy,
                                     userdata_root=w.fx.userdata, include_image=False)
        assert result["ok"]
        with w.fx.reader.grant(w.fx.actor) as g:
            assert g.lineage == ("wahlap", card, ())
            assert g.current["profile"]["userid"] == card
            assert all("song_detail" not in r and "tone_flg" not in r for r in g.current["songs"])
            return g.publication_id, g.current

    return w, pull


def cn(level, plays, stamp, *, score=820000, best=None):
    return dict(song_no=1, level=level, stage_cnt=plays, high_score=score, best_score_rank=4,
                clear_cnt=1, full_combo_cnt=0, dondaful_combo_cnt=0, song_detail={}, tone_flg=0,
                update_datetime=local(stamp).isoformat(" ") if stamp else None,
                highscore_datetime=local(best or stamp).isoformat(" ") if best or stamp else None)


def test_wahlap_lower_courses_keep_their_own_clocks_across_overwrites(wahlap_pull):
    from da2.wahlap import UpstreamError
    from taiko_bot.makina.release_calendar import ANCHOR, WEEK

    w, pull = wahlap_pull
    w.now = ANCHOR + WEEK - 300
    old = w.now - 400
    charts = {i: f"song:1:course:{i}" for i in range(1, 5)}
    first, _ = pull([cn(level, 8, old) for level in charts])
    verify(w, 0)
    lock(w, 1, 4)
    w.now += 600
    latest = w.now - 30
    previous_week = ANCHOR + WEEK - 30
    fresh = [cn(1, 9, previous_week, score=840000), cn(2, 9, latest, score=850000, best=old),
             cn(3, 9, None, score=870000), cn(4, 9, latest, score=880000)]
    with pytest.raises(UpstreamError):
        pull(fresh, owner="10002")
    with w.fx.reader.grant(w.fx.actor) as g:
        assert g.publication_id == first
    current, saved = pull(fresh)
    assert saved["_meta"]["synced_at"] == local(w.now - 1).isoformat()
    assert {row["level"]: row["stage_cnt"] for row in saved["songs"]} == {1: 9, 2: 9, 3: 9, 4: 8}
    w.now += 120
    assert pull(fresh)[0] == current
    verify(w, 3)
    assert rows(w, "SELECT chart,kind,occurred_at,reward_week FROM practice_event ORDER BY id") == [
        (charts[1], "play", previous_week, ANCHOR), (charts[1], "growth-pb", previous_week, ANCHOR),
        (charts[2], "play", latest, ANCHOR + WEEK),
        (charts[3], "play", None, None), (charts[3], "growth-pb", None, None)]
    assert rows(w, "SELECT week,chart,slot FROM weekly_reward_opportunity ORDER BY week") == [
        (ANCHOR, charts[1], 1), (ANCHOR + WEEK, charts[2], 1)]
    w.now += 120
    # Partial lists and a restored lower count cannot prove a fresh debut.
    pull(fresh[:2])
    w.now += 120
    pull(fresh[:2] + [cn(3, 1, w.now - 20, score=880000)])
    w.now += 120
    pull(fresh[:2] + [cn(3, 9, w.now - 20, score=880000)])
    verify(w, 0)
    w.now += 120
    pull(fresh[:2] + [cn(3, 10, w.now - 20, score=900000)])
    verify(w, 1)
    assert rows(w, "SELECT chart,kind,occurred_at FROM practice_event ORDER BY id")[5:] == [
        (charts[3], "play", w.now - 20), (charts[3], "growth-pb", w.now - 20)]
    assert rows(w, "SELECT week,chart,slot FROM weekly_reward_opportunity ORDER BY week,slot") == [
        (ANCHOR, charts[1], 1), (ANCHOR + WEEK, charts[2], 1), (ANCHOR + WEEK, charts[3], 2)]


def test_wahlap_undated_changes_do_not_establish_attendance_in_a_week(wahlap_pull):
    w, pull = wahlap_pull
    old = w.now - 60
    pull([cn(i, 8, old) for i in range(1, 6)])
    verify(w, 0)
    w.now += 120
    clocks = [None, local(w.now).date().isoformat(), "not-a-time",
              local(w.now + 600).isoformat(), local(old - 1).isoformat()]
    _, saved = pull([dict(cn(i, 9, None), update_datetime=value) for i, value in enumerate(clocks, 1)])
    assert [row["update_datetime"] for row in sorted(saved["songs"], key=lambda row: row["level"])] == clocks
    verify(w, 3)
    observed = rows(w, "SELECT chart,kind,occurred_at,reward_week,detail FROM practice_event ORDER BY chart")
    assert [(chart, kind, at, week) for chart, kind, at, week, _ in observed] == [
        (f"song:1:course:{i}", "play", None, None) for i in range(1, 4)]
    assert all(json.loads(body)["attribution"] == "observed_change_only" for *_, body in observed)
    assert not rows(w, "SELECT slot FROM weekly_reward_opportunity")
    assert not rows(w, "SELECT id FROM reward")
