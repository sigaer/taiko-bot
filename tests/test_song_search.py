"""Regression cases for mixed-width titles and misspelled name fragments."""

import importlib.util
import json
from pathlib import Path
import sys
from types import ModuleType

from fuzzywuzzy import fuzz
import pytest
from sakura_taiko_core.chart import identity
from taiko_application.query import SongQueryContext, query_music
from taiko_application.query.song_matching import normalize_song_query, song_similarity


SONGS = [
    {"id": 1459, "level_5": 9, "song_name": "给我听Waruloo大人的歌！", "song_name_jp": "ワルルーさまの歌を聴けぇ！"},
    {"id": 1031, "song_name_jp": "Hello, Worldooon!!"},
    {"id": 649, "level_5": 9, "song_name_jp": "毒LOＣＡＮdy♡"},
    {"id": 935, "song_name_jp": "MagiCatz"},
    {"id": 354, "song_name_jp": "さいたま2000"},
]
ALIASES = [{"id": 649, "aliases": ["毒糖", "Poison Candy"]}]


def context(query, *, songs=SONGS, aliases=ALIASES, **options):
    _, by_id, by_title = identity.build_group_maps(songs)
    return SongQueryContext(songs, aliases, by_id, by_title, fuzz.ratio, query=query, **options)


@pytest.mark.parametrize("query,song_id,mode", [
    ("waruloo", 1459, "partial_name"),
    ("warulooo", 1459, "fuzzy"),
    ("waruioo", 1459, "fuzzy"),
    ("ＷＡＲＵＬＯＯＯ", 1459, "fuzzy"),
    ("毒loca", 649, "partial_name"),
    ("毒ＬＯＣＡ", 649, "partial_name"),
    ("毒locandy♡", 649, "exact_name"),
    ("さいたま２０００", 354, "exact_name"),
    ("ｉｄ６４９", 649, "exact_id"),
    ("ｐｏｉｓｏｎ　ｃａｎｄｙ", 649, "exact_alias"),
])
def test_title_and_alias_queries(query, song_id, mode):
    rows, actual_mode = query_music(context(query))
    assert actual_mode == mode
    assert len(rows) == 1
    assert rows[0][0] == song_id
    if mode == "fuzzy":
        assert rows[0][2] >= 85


@pytest.mark.parametrize("query", ["", "  ", None])
def test_empty_queries(query):
    assert query_music(context(query)) == ([], None)


def test_normalization_keeps_symbols_and_version_numbers():
    assert normalize_song_query(" 毒LOＣＡＮdy♡ ") == "毒locandy♡"
    assert normalize_song_query("Ａ　Ｂ ２０００！") == "ab2000!"
    assert normalize_song_query("Song 2 +") != normalize_song_query("Song 3 +")
    assert normalize_song_query("Song +") != normalize_song_query("Song -")


def test_literal_name_wins_over_normalized_collision():
    songs = [{"id": 1, "song_name_jp": "AB"}, {"id": 2, "song_name_jp": "A B"}]
    assert query_music(context("A B", songs=songs, aliases=[])) == ([[2, "A B"]], "exact_name")
    rows, mode = query_music(context("ＡＢ", songs=songs, aliases=[]))
    assert mode == "exact_name"
    assert {row[0] for row in rows} == {1}  # Same-title group collapses its versions.


def test_literal_alias_wins_over_normalized_name():
    songs = [{"id": 1, "song_name_jp": "ＳＨＯＲＴ"}, {"id": 2, "song_name_jp": "Other"}]
    aliases = [{"id": 2, "aliases": ["short"]}]
    assert query_music(context("short", songs=songs, aliases=aliases)) == ([[2, "Other"]], "exact_alias")


def test_disabling_fuzzy_and_partial_matching():
    assert query_music(context("warulooo", allow_fuzzy=False)) == ([], None)
    assert query_music(context("waruloo", allow_partial=False, allow_fuzzy=False)) == ([], None)
    assert query_music(context("毒loca", allow_partial=False, allow_fuzzy=False)) == ([], None)
    query, candidate = "warulooo", normalize_song_query(SONGS[0]["song_name"])
    assert song_similarity(query, candidate, fuzz.ratio, allow_partial=False) == fuzz.ratio(query, candidate)


@pytest.mark.parametrize("query,candidate", [
    ("waru", "xxwaruxx"),
    ("12345", "xx1234xx"),
    ("warulooo", "waru"),
    ("warulooo", "completelyunrelated"),
])
def test_weak_fragments_are_not_promoted(query, candidate):
    assert song_similarity(query, candidate, fuzz.ratio, allow_partial=True) == fuzz.ratio(query, candidate)


def test_long_alias_can_recover_a_misspelled_fragment():
    aliases = [{"id": 1459, "aliases": ["please listen to waruloo singing"]}]
    rows, mode = query_music(context("warulooo", songs=[{"id": 1459, "song_name_jp": "Target"}], aliases=aliases))
    assert mode == "fuzzy"
    assert rows[0][0] == 1459
    assert 85 <= rows[0][2] < 100


@pytest.fixture
def client_provider(tmp_path, monkeypatch):
    # Load the actual adapter without registering NoneBot plugins or reading config.
    import taiko_bot
    public_dir = Path(taiko_bot.__file__).parent / "runtime" / "public"
    package_name = "_song_search_test_public"
    package = ModuleType(package_name)
    package.__path__ = [str(public_dir)]
    config = ModuleType(package_name + ".config")
    config.root = lambda: tmp_path
    monkeypatch.setitem(sys.modules, package_name, package)
    monkeypatch.setitem(sys.modules, config.__name__, config)
    spec = importlib.util.spec_from_file_location(package_name + ".client_provider", public_dir / "client_provider.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    songs_dir = tmp_path / "songs"
    songs_dir.mkdir()
    (songs_dir / "song_data.json").write_text(json.dumps(SONGS), encoding="utf-8")
    (songs_dir / "song_alias.json").write_text(json.dumps(ALIASES), encoding="utf-8")
    yield module, songs_dir
    for suffix in ("provider", "client_provider", "resolve"):
        sys.modules.pop(package_name + "." + suffix, None)


@pytest.mark.parametrize("query", ["waruloo", "warulooo", "毒loca", "さいたま２０００", "ｐｏｉｓｏｎ　ｃａｎｄｙ"])
def test_client_uses_same_matching(query, client_provider):
    client, _ = client_provider
    assert client._query_music_with_mode(query) == query_music(context(query))


@pytest.mark.parametrize("query", ["hiddenname", "hiddennam", "hiddennamee"])
def test_client_excludes_hidden_aliases_from_every_stage(query, client_provider):
    client, songs_dir = client_provider
    songs = SONGS + [{"id": 1429, "song_name_jp": "Hidden"}]
    (songs_dir / "song_data.json").write_text(json.dumps(songs), encoding="utf-8")
    (songs_dir / "song_alias.json").write_text(json.dumps([{"id": 1429, "aliases": ["hiddenname"]}]), encoding="utf-8")
    rows, _ = client._query_music_with_mode(query)
    assert all(row[0] != 1429 for row in rows)


def test_client_keeps_duplicate_version_ids(client_provider):
    client, songs_dir = client_provider
    songs = [{"id": 10, "song_name_jp": "Song"}, {"id": 11, "song_name_jp": "Song"}]
    (songs_dir / "song_data.json").write_text(json.dumps(songs), encoding="utf-8")
    rows, mode = client._query_music_with_mode("Song")
    assert mode == "exact_name"
    assert [row[0] for row in rows] == [10, 11]


def test_client_normalizes_alias_ids(client_provider):
    client, songs_dir = client_provider
    (songs_dir / "song_alias.json").write_text(json.dumps([
        {"id": "0649", "aliases": ["candy"]},
        {"aliases": ["missingid"]},
    ]), encoding="utf-8")
    assert client._query_music_with_mode("candy") == ([[649, "毒LOＣＡＮdy♡"]], "exact_alias")


def run_what_song(profile, query, monkeypatch):
    import importlib
    from taiko_application.commands import CommandContext, SongPorts, execute_song

    config = sys.modules["_song_search_test_public.config"]
    monkeypatch.setattr(config, "profile", lambda: profile, raising=False)
    provider = importlib.import_module("_song_search_test_public.provider")
    return execute_song(
        CommandContext(profile=profile, text=f"{query}是什么歌"),
        SongPorts(
            _extract_what_song_query=lambda text: text.removesuffix("是什么歌"),
            _is_rejected_fuzzy_query_result=provider.rejected_fuzzy,
            _resolve_what_song_query=provider.resolve_song_choices,
        ),
    )


@pytest.mark.parametrize("profile", ["center", "client"])
@pytest.mark.parametrize("count", [10, 11])
def test_what_song_candidate_limit(profile, count, client_provider, monkeypatch):
    _, songs_dir = client_provider
    songs = [{"id": i, "song_name_jp": f"Track {i}"} for i in range(1, count + 1)]
    (songs_dir / "song_data.json").write_text(json.dumps(songs), encoding="utf-8")
    (songs_dir / "song_alias.json").write_text(json.dumps([{"id": 1, "aliases": ["t"]}]), encoding="utf-8")

    result = run_what_song(profile, "a", monkeypatch)
    assert (result.kind, result.delivery) == ("text", "direct")
    if count == 10:
        assert result.payload.splitlines() == ["你要找的可能是："] + [
            f"id{i} Track {i}" for i in range(1, 11)
        ]
    else:
        assert result.payload == "找到 11 首相关歌曲，请输入更完整的关键词进行查询。"

    exact = run_what_song(profile, "t", monkeypatch)
    assert (exact.kind, exact.payload) == ("fumen", ("Oni", "1"))


@pytest.mark.parametrize("profile", ["center", "client"])
@pytest.mark.parametrize("query,song_id", [("waruloo", 1459), ("warulooo", 1459), ("毒loca", 649)])
def test_what_song_command_uses_fixed_matching(profile, query, song_id, client_provider, monkeypatch):
    result = run_what_song(profile, f"里{query}", monkeypatch)
    if profile == "client" and query == "warulooo":
        assert result.kind == "fuzzy_fumen"
        assert result.difficulty == "InnerOni"
        assert result.payload[0][0] == song_id
    else:
        assert result.kind == "fumen"
        assert result.payload == ("InnerOni", str(song_id))


@pytest.mark.parametrize("profile", ["center", "client"])
def test_what_song_inner_oni_candidates(profile, client_provider, monkeypatch):
    _, songs_dir = client_provider
    songs = [
        dict(id=617, song_name="风云志士", level_5="-"),
        dict(id=663, song_name="风云！鼓棒老师", level_5=9),
        dict(id=664, song_name="鼓棒练习", level_5="10"),
    ]
    (songs_dir / "song_data.json").write_text(json.dumps(songs), encoding="utf-8")
    aliases = [dict(id=i, aliases=["风鼓"]) for i in (617, 663)]
    (songs_dir / "song_alias.json").write_text(json.dumps(aliases), encoding="utf-8")

    def lookup(query):
        return run_what_song(profile, query, monkeypatch)

    for query in ("里风云", "里 风鼓"):
        result = lookup(query)
        assert (result.kind, result.payload) == ("fumen", ("InnerOni", "663"))
    for query in ("里风云志士", "里id617"):
        result = lookup(query)
        assert (result.kind, result.payload) == ("text", "未找到匹配的里谱。")
    for query in ("风云", "鬼风云"):
        assert lookup(query).payload.splitlines()[1:] == ["id617 风云志士", "id663 风云！鼓棒老师"]
    assert lookup("里鼓棒").payload.splitlines()[1:] == ["id663 风云！鼓棒老师", "id664 鼓棒练习"]


@pytest.mark.parametrize("profile", ["center", "client"])
def test_what_song_inner_oni_version_and_id(profile, client_provider, monkeypatch):
    _, songs_dir = client_provider
    songs = [dict(id=1, song_name="同名", level_5="-"), dict(id=2, song_name="同名", level_5=9)]
    (songs_dir / "song_data.json").write_text(json.dumps(songs), encoding="utf-8")
    assert run_what_song(profile, "里同名", monkeypatch).payload == ("InnerOni", "2")
    assert run_what_song(profile, "里id1", monkeypatch).payload == "未找到匹配的里谱。"


@pytest.mark.parametrize("profile", ["center", "client"])
def test_version_labels_only_on_colliding_choices(profile, client_provider, monkeypatch):
    _, directory = client_provider
    songs = [
        dict(id=693, song_name="Yuuwaku", song_name_jp="誘惑", subtitle="--GLAY",
             tja_path="Pop/Yuuwaku/Yuuwaku.tja", level_4=7, max_combo=[144, 203, 415, 569]),
        dict(id=101191, song_name="誘惑", song_name_jp="誘惑", subtitle="--GLAY",
             tja_path="Pop/Yuuwaku/Yuuwaku Kanjani no Shiwake Eight Chart.tja",
             level_4=6, max_combo=[407] * 4),
        dict(id=716, song_name_jp="彼は誰時の誘惑", level_4=9),
    ]
    (directory / "song_data.json").write_text(json.dumps(songs))
    (directory / "song_alias.json").write_text(json.dumps([dict(id=s["id"], aliases=["共通"]) for s in songs]))
    versions = ["id693 誘惑（常规版 · 鬼★7 569连）", "id101191 誘惑（関ジャニの仕分け∞版 · 鬼★6 407连）"]
    for query in ("诱惑", "誘惑"):
        assert run_what_song(profile, query, monkeypatch).payload.splitlines()[1:] == versions
    assert run_what_song(profile, "共通", monkeypatch).payload.splitlines()[1:] == [
        *versions, "id716 彼は誰時の誘惑"]
    assert run_what_song(profile, "id693", monkeypatch).payload == ("Oni", "693")
    provider = sys.modules["_song_search_test_public.provider"]
    assert provider.resolve("诱惑", "诱惑") == [[693, "誘惑", 90], [101191, "誘惑", 90]]


def test_version_labels_use_artist_and_selected_chart(client_provider, monkeypatch):
    _, directory = client_provider
    songs = [
        dict(id=10, song_name="Rainbow", song_name_jp="虹", subtitle="--Aqua Timez/Gokusen",
             level_4=6, level_5=9, max_combo=[0, 0, 0, 327, 550]),
        dict(id=11, song_name="Niji", song_name_jp="虹", subtitle="Fischer's", level_4=6,
             level_5=10, max_combo=None, tja_path="private/path/unknown.tja"),
    ]
    (directory / "song_data.json").write_text(json.dumps(songs))
    assert run_what_song("center", "里虹", monkeypatch).payload.splitlines()[1:] == [
        "id10 虹（Aqua Timez · 里★9 550连）", "id11 虹（Fischer's · 里★10）"]
    assert run_what_song("center", "虹", monkeypatch).payload.splitlines()[1:] == [
        "id10 虹（Aqua Timez · 鬼★6 327连）", "id11 虹（Fischer's · 鬼★6）"]
