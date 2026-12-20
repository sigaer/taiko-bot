"""The OurTaiko handoff: its table definition, and the migration file end to end.

The round trip needs a disposable PostgreSQL (DA2_SLIM_TEST_DSN, as for
test_slim_backfill) and ``psql`` (PSQL, default ``psql``).  It creates and
drops its own databases and refuses a cluster that holds ``taiko_da2``.
"""

import io
import json
import os
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from scripts.ourtaiko_handoff import export as handoff
from scripts.ourtaiko_handoff import model

ROOT = Path(__file__).resolve().parents[2]
OT = "a" * 32
PSQL = os.getenv("PSQL", "psql")


def test_checked_in_schema_and_diagram_match_the_definition():
    for path, text in model.rendered().items():
        assert path.read_text(encoding="utf-8") == text, f"run python -m scripts.ourtaiko_handoff.model ({path.name})"


def test_every_reference_points_at_a_key_and_the_schema_name_is_checked():
    for table in model.TABLES:
        assert set(table.key) <= set(table.names)
        for column in table.columns:
            if column.ref:
                target, key = column.ref.split(".")
                assert model.BY_NAME[target].key == (key,)
    assert "CREATE TABLE IF NOT EXISTS other.song" in model.ddl("other")
    for bad in ("", "Taiko", "a;drop", "a.b"):
        with pytest.raises(ValueError):
            model.ddl(bad)


def test_crown_prefers_the_icon_hiroba_reports_over_its_counts():
    assert [handoff.crown(None, *counts) for counts in ((0, 0, 0), (2, 0, 0), (2, 1, 0), (2, 1, 1))] == [0, 1, 2, 3]
    assert handoff.crown("silver", 0, 0, 0) == 1
    assert handoff.crown("gold", 0, 0, 0) == 2
    assert handoff.crown("dondaful", 0, 0, 0) == 3
    assert handoff.crown("played", 5, 0, 0) == 0
    with pytest.raises(ValueError):
        handoff.crown("platinum", 0, 0, 0)


def test_difficulties_are_keyed_by_song_course_and_side():
    found = handoff.difficulty_ids([
        {"id": OT, "difficulties": [
            {"id": 11, "course": "Oni", "side": "single"},
            {"id": 12, "course": "Edit", "side": "p1"},
            {"id": 13, "course": "Ura"},
            {"id": 14, "course": "Tower", "side": "single"},
            {"id": "15", "course": "Easy", "side": "single"},
            {"id": 16, "course": "Hard", "side": "single"},
            {"id": 17, "course": "hard", "side": "single"},
        ]},
        {"id": None, "difficulties": [{"id": 20, "course": "Oni"}]},
        "junk",
    ])
    assert found == {(OT, 4, "single"): 11, (OT, 5, "p1"): 12, (OT, 5, "single"): 13, (OT, 3, "single"): None}


def test_copy_fields_escape_what_the_text_format_reserves():
    assert handoff.copy_text(None) == "\\N"
    assert handoff.copy_text("a\tb\\c\nd\re") == "a\\tb\\\\c\\nd\\re"
    assert handoff.copy_text(12) == "12"
    with pytest.raises(ValueError):
        handoff.copy_text("a\x00b")
    out = handoff.Output(io.BytesIO())
    assert out.copy("_t", ("a", "b"), [(1, None), ("x", "\\.")]) == 2
    assert out.handle.getvalue().decode() == "COPY _t (a, b) FROM stdin;\n1\t\\N\nx\t\\\\.\n\\.\n\n"
    with pytest.raises(ValueError):
        out.copy("_t", ("a", "b"), [(1,)])


def test_owner_maps_are_explicit_and_unambiguous(tmp_path):
    good = tmp_path / "owners.csv"
    good.write_text("source_id,ourtaiko_user_id\n1,u1\n2,u1\n", encoding="utf-8")
    assert handoff.owners(good) == {"1": "u1", "2": "u1"}
    as_json = tmp_path / "owners.json"
    as_json.write_text(json.dumps([{"source_id": "1", "ourtaiko_user_id": "u1"}]), encoding="utf-8")
    assert handoff.owners(as_json) == {"1": "u1"}
    for text in ("source_id,ourtaiko_user_id\n1,u1\n1,u2\n", "source_id,ourtaiko_user_id\n1,\n", "source_id\n1\n"):
        bad = tmp_path / "bad.csv"
        bad.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            handoff.owners(bad)


needs_database = pytest.mark.skipif(
    not os.getenv("DA2_SLIM_TEST_DSN") or not shutil.which(PSQL),
    reason="requires a disposable PostgreSQL (DA2_SLIM_TEST_DSN) and psql",
)

SOURCE = """
INSERT INTO da2_slim.song(id,title,title_jp,extra) VALUES
  (1,E'tab\\there \\\\ back\\nline','日本語','{"subtitle":"sub","type":"流行音乐","bpm":"132-180","shelf_status":0}'),
  (100001,'local only','','{"subtitle":"","type":"","bpm":"0","shelf_status":2}');
INSERT INTO da2_slim.chart(id,song_id,course,side,stars,notes,rating_constant) VALUES
  (10,1,4,'single',8,500,9.25),(11,1,5,'single',10,900,NULL),(12,1,4,'p1',8,NULL,NULL),(20,100001,4,'single',6,NULL,NULL);
INSERT INTO da2_slim.song_external_id VALUES ('ourtaiko',%(ot)s,1),('legacy','900',1),('nijiiro','77',1);
INSERT INTO da2_slim.score_source(id,kind,region,extra) VALUES
  ('p1','real','cn','{"current_present":true,"writer_source":"wahlap"}'),
  ('h1','real','overseas','{"current_present":true,"writer_source":"hiroba"}'),
  ('m1','merged','unknown','{"current_present":true,"writer_source":"merged-bind"}'),
  ('gone','real','cn','{"current_present":true,"deleted":true}'),
  ('old','real','cn','{"current_present":false}');
INSERT INTO da2_slim.chart_score(source_id,chart_id,high_score,good_cnt,ok_cnt,ng_cnt,combo_cnt,pound_cnt,
    best_score_rank,stage_cnt,clear_cnt,full_combo_cnt,dondaful_combo_cnt,extra) VALUES
  ('p1',10,990000,480,20,0,500,33,7,12,5,1,0,'{"highscore_datetime":"2026-12-01 20:00:00","update_datetime":"2026-12-02 21:30:00"}'),
  ('p1',11,700000,600,200,100,300,0,3,2,0,0,0,'{"highscore_datetime":"not a time"}'),
  ('h1',10,950000,0,0,0,0,0,6,0,0,0,0,'{"_hiroba_crown":"silver","_hiroba_badge":"pink"}'),
  ('m1',10,990000,480,20,0,500,33,7,12,5,1,0,'{}'),
  ('gone',10,1,0,0,0,0,0,0,1,0,0,0,'{}');
INSERT INTO da2_catalog.ourtaiko_input VALUES
  (gen_random_uuid(),'old','[{"id":"x","difficulties":[]}]',now()-interval '1 day'),
  (gen_random_uuid(),'new',%(feed)s,now());
"""
FEED = [{"id": OT, "difficulties": [{"id": 501, "course": "Oni", "side": "single"},
                                     {"id": 502, "course": "Oni", "side": "p1"}]}]


@pytest.fixture
def databases():
    import psycopg2

    dsn = os.environ["DA2_SLIM_TEST_DSN"]
    admin = psycopg2.connect(dsn)
    admin.autocommit = True
    made = []
    with admin.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname='taiko_da2'")
        if cur.fetchone() is not None:
            admin.close()
            raise RuntimeError("refusing a cluster that holds taiko_da2")

    def make():
        name = "da2_handoff_test_" + uuid4().hex[:12]
        with admin.cursor() as cur:
            cur.execute(f'CREATE DATABASE "{name}"')
        conn = psycopg2.connect(dsn, dbname=name)
        made.append((name, conn))
        return name, conn

    try:
        yield make
    finally:
        for name, conn in made:
            conn.close()
            with admin.cursor() as cur:
                cur.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        admin.close()


def source_database(make):
    _, conn = make()
    tables = (ROOT / "da2/slim/sql/schema.sql").read_text(encoding="utf-8").split("REVOKE ALL")[0]
    with conn, conn.cursor() as cur:
        cur.execute("CREATE SCHEMA da2_slim; CREATE SCHEMA da2_catalog;"
                    "CREATE TABLE da2_catalog.ourtaiko_input(run_id uuid,digest text,charts jsonb,fetched_at timestamptz)")
        cur.execute(tables)
        cur.execute(SOURCE, {"ot": OT, "feed": json.dumps(FEED)})
    return conn


def write(conn, path, **options):
    with open(path, "wb") as handle:
        return handoff.export(conn, handle, **options)


def apply(path, database):
    import psycopg2.extensions

    options = psycopg2.extensions.parse_dsn(os.environ["DA2_SLIM_TEST_DSN"])
    options["dbname"] = database
    return subprocess.run([PSQL, "-X", "-q", "-d", psycopg2.extensions.make_dsn(**options), "-f", str(path)],
                          capture_output=True, text=True)


def rows(conn, query):
    with conn, conn.cursor() as cur:
        cur.execute(query)
        return cur.fetchall()


@needs_database
def test_one_file_builds_the_catalogue_and_loads_scores_by_chart(databases, tmp_path):
    source = source_database(databases)
    name, target = databases()

    report = write(source, tmp_path / "owned.sql", owner_map={"p1": "user-1"})
    assert report["counts"] == {"song": 2, "chart": 4, "song_external_id": 2, "player": 1, "chart_score": 2}
    assert report["ourtaiko_catalogue"]["digest"] == "new"
    assert report["songs_without_ourtaiko_id"] == [{"song_id": 100001, "title": "local only"}]
    assert [(c["song_id"], c["course"], c["side"], c["song_in_ourtaiko"], c["scores"])
            for c in report["charts_without_ourtaiko_difficulty"]] == [(1, 5, "single", True, 1), (100001, 4, "single", False, 0)]
    assert report["scores_without_ourtaiko_difficulty"] == 1

    done = apply(tmp_path / "owned.sql", name)
    assert done.returncode == 0, done.stderr
    assert rows(target, "SELECT id,ourtaiko_id,title,title_jp,subtitle,category,bpm,arcade_status FROM taiko_bot.song ORDER BY id") == [
        (1, OT, "tab\there \\ back\nline", "日本語", "sub", "流行音乐", "132-180", 0),
        (100001, None, "local only", None, None, None, None, 2)]
    assert rows(target, "SELECT id,course,side,ourtaiko_difficulty_id FROM taiko_bot.chart ORDER BY id") == [
        (10, 4, "single", 501), (11, 5, "single", None), (12, 4, "p1", 502), (20, 4, "single", None)]
    assert rows(target, "SELECT namespace,external_id,song_id FROM taiko_bot.song_external_id ORDER BY 1") == [
        ("legacy", "900", 1), ("nijiiro", "77", 1)]
    assert rows(target, "SELECT id,kind,region,data_source,ourtaiko_user_id FROM taiko_bot.player") == [
        ("p1", "real", "cn", "wahlap", "user-1")]
    assert rows(target, "SELECT chart_id,crown,best_score_rank,high_score,stage_cnt,highscore_at::text,updated_at::text "
                        "FROM taiko_bot.chart_score ORDER BY chart_id") == [
        (10, 2, 7, 990000, 12, "2026-12-01 20:00:00", "2026-12-02 21:30:00"), (11, 0, 3, 700000, 2, None, None)]

    # A later, wider export: the claimed owner stays, a score removed at the source goes.
    with source, source.cursor() as cur:
        cur.execute("DELETE FROM da2_slim.chart_score WHERE source_id='p1' AND chart_id=11")
    report = write(source, tmp_path / "all.sql", unclaimed=True)
    assert report["counts"]["player"] == 2 and report["counts"]["chart_score"] == 2 and report["players_with_owner"] == 0
    done = apply(tmp_path / "all.sql", name)
    assert done.returncode == 0, done.stderr
    assert rows(target, "SELECT id,ourtaiko_user_id FROM taiko_bot.player ORDER BY id") == [("h1", None), ("p1", "user-1")]
    assert rows(target, "SELECT player_id,chart_id,crown,clear_cnt FROM taiko_bot.chart_score ORDER BY 1,2") == [
        ("h1", 10, 1, 0), ("p1", 10, 2, 5)]

    # Derived, deleted and stale accounts cannot be mapped; a failed file leaves nothing behind.
    for account in ("m1", "gone", "old", "nobody"):
        with pytest.raises(ValueError):
            write(source, tmp_path / "bad.sql", owner_map={account: "user-2"})
    other, empty = databases()
    broken = (tmp_path / "all.sql").read_text(encoding="utf-8").replace("IF loaded <> 2 THEN", "IF loaded <> 3 THEN")
    (tmp_path / "broken.sql").write_text(broken, encoding="utf-8")
    done = apply(tmp_path / "broken.sql", other)
    assert done.returncode != 0 and "expected" in done.stderr
    assert rows(empty, "SELECT to_regnamespace('taiko_bot')") == [(None,)]

    catalogue = write(source, tmp_path / "catalogue.sql")
    assert catalogue["counts"]["player"] == 0 and catalogue["counts"]["chart_score"] == 0
    assert apply(tmp_path / "catalogue.sql", other).returncode == 0
    assert rows(empty, "SELECT count(*) FROM taiko_bot.chart") == [(4,)]
