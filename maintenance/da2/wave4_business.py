"""Closed loop with a deterministic, non-user score stream. No external transport."""

from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid5

from da2 import runtime
from taiko_store import PublicationStore
from wave4_probe import RUN, check

PLAYER = "94000044003"
ACTOR = "onebot_v11:94000044003"
ROOT = Path("/nonexistent/wave4")
SONGS = ROOT / "songs"
BATCH = Path("/home/sigaer/.taiko-owner-review/BOT-R2.2/段位样式/状态")
MAKINA = ROOT / "makina"
START = int(datetime.fromisoformat("2026-12-01T10:00:00+08:00").timestamp())
PLAY = START + 8 * 86400
CLAIM = PLAY + 7 * 86400
IDS = (
    352,
    1409,
    1359,
    1373,
    1353,
    1374,
    1376,
    1312,
    1300,
    1301,
    1144,
    1136,
    1331,
    1299,
    1286,
    1284,
    1285,
    1281,
    1283,
    924,
    1187,
    1204,
    1186,
    842,
    384,
    303,
)


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def score_data(played, refresh=False):
    now = PLAY if played else (PLAY - 120 if refresh else START - 60)
    rows = []
    for i in IDS:
        rows.append(
            dict(
                song_no=i,
                level=4,
                high_score=985000 if played else 820000,
                stage_cnt=8 + int(played),
                best_score_rank=5 if played else 4,
                clear_cnt=2 if played else 1,
                full_combo_cnt=int(played),
                dondaful_combo_cnt=0,
                crown="gold" if played else "silver",
                update_datetime=iso(now - 20),
            )
        )
    if played:
        for i in (1074, 1135, 882, 962):
            rows.append(
                dict(
                    song_no=i,
                    level=4,
                    high_score=995000,
                    stage_cnt=1,
                    best_score_rank=5,
                    clear_cnt=1,
                    full_combo_cnt=1,
                    dondaful_combo_cnt=0,
                    crown="gold",
                    update_datetime=iso(now - 20),
                )
            )
    return dict(
        songs=rows, _meta=dict(source="wahlap", source_account=PLAYER, merge_topology=[], synced_at=iso(now))
    )


def score(played, refresh=False):
    source = PublicationStore(ROOT, PLAYER)
    sequence = 3 if played else 2 if refresh else 1
    nonce = uuid5(UUID(RUN), "score/" + str(sequence)).hex
    payload = json.dumps(score_data(played, refresh), separators=(",", ":")).encode()
    for _ in range(2):
        with source.exclusive():
            saved = source.commit({"current": payload}, transaction_id=nonce)
            check(saved["sequence"] == sequence and saved["commitId"] == nonce)
    with source.shared():
        check(source.view()["commitId"] == nonce)
        check(source.repository.current_document() == score_data(played, refresh))
    with runtime.session("score", readonly=True) as cur:
        cur.execute(
            "SELECT count(*) FROM score.outbox WHERE effect_ref=%s AND aggregate_id=%s",
            (nonce, "score/" + RUN + "/" + PLAYER),
        )
        check(cur.fetchone() == (1,))
    if played:
        from taiko_store import practice_evidence

        for _ in range(2):
            with source.exclusive():
                practice_evidence.checkpoint(source, source.view())
        watched = {"song:" + str(i) + ":course:4" for i in (1074, 1135, 882, 962)}
        with source.shared():
            records = practice_evidence.read(source, 1, uuid5(UUID(RUN), "score/1").hex, 3, watched)
            check(len(records) == 2 and len(records[-1][1]["songs"]) == 4)
            print("practice checkpoint replay 2 transitions 4 new charts")
    print(
        "score sequence",
        sequence,
        "charts",
        len(score_data(played, refresh)["songs"]),
        "committed and replayed, one outbox",
    )


def reader():
    from taiko_bot.makina.native import NativeReader
    from taiko_bot.runtime.player.center.binding_snapshot import native_binding

    return NativeReader(
        SimpleNamespace(native_binding=lambda actor: native_binding(None, actor)), ROOT, SONGS, BATCH, MAKINA
    )


def engine():
    from taiko_bot.makina.engine import GrowthEngine

    return GrowthEngine(MAKINA / "growth.sqlite3")


def batches():
    from taiko_bot.portfolio.batch import BatchStore

    return BatchStore(BATCH, PLAYER, makina_root=MAKINA)


def offer():
    from taiko_bot.runtime.player.center.bot_binding_mutation import mutate_bot_binding
    from taiko_bot.portfolio import policy
    from taiko_bot.portfolio.acceptance import digest
    from taiko_bot.portfolio.inputs import shelf
    from taiko_bot.portfolio.worker import execute
    from taiko_bot.portfolio.public_materials import PublicMaterials

    mutate_bot_binding(ACTOR, "upsert", value=PLAYER, source="wahlap", connection_factory=None)
    store = PublicationStore(ROOT, PLAYER)
    with store.shared():
        head = store.view()
        current = store.repository.current_document()
    check(head["sequence"] == 1)
    version = policy.selected()
    check(version == policy.R3)
    signature = digest(current)
    key = policy.material_key(BATCH, PLAYER, SONGS)

    def build():
        request = dict(
            root=str(BATCH),
            songs=str(SONGS),
            player=PLAYER,
            publication=head["commitId"],
            fingerprint=signature,
            current=current,
            observed_at=START - 60,
            policy=version,
        )
        with PublicMaterials().activate():
            result = execute(request)
        print("R3 calculated", len(result["candidatePool"]))
        return result

    store = batches()

    def query():
        return store.query(
            head["commitId"],
            signature,
            current,
            build,
            sequence=1,
            policy_version=version,
            material_key=key,
            eligible=shelf(SONGS, version),
        )

    batch = query()
    check(batch["batchId"] == query()["batchId"])
    with reader().grant(ACTOR) as grant:
        cards = grant.actions()
        check(cards)
        print("batch committed and reused, displayed", len(cards))


def deliver():
    from taiko_bot.makina.sheet_delivery import prepare

    for attempt in range(2):
        with reader().grant(ACTOR) as grant:
            cards = grant.actions()
            batch = cards[0]["batchId"]
            ids = [c["actionId"] for c in cards]
            context = prepare(grant, batch, ids)
            grant._batch.deliver(batch, ids, record_sheet=True, growth=context, timestamp=iso(START))
        with reader().grant(ACTOR) as grant:
            state = engine().execute(grant, now=START, validate=grant.verify)
            check(state["settled"] == 0)
    store = batches()
    delivered = [ev for ev in store.events() if ev["eventType"] == "RecommendationDelivered"]
    check(len(delivered) == len(ids) and len(store.growth_deliveries(0)) == 1)
    print("local sheet acknowledgement", len(ids), "delivery receipts 1")


def execute(case):
    if case == "refresh":
        return score(False, True)
    if case in ("score", "play", "score-check"):
        return score(case != "score")
    if case == "offer":
        return offer()
    if case == "deliver":
        return deliver()
    from wave4_lifecycle import execute_step

    execute_step(case)
