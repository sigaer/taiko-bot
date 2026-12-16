from __future__ import annotations

import subprocess
import pytest
from pathlib import Path

from taiko_bot.offline import branch_audio_manifest
from taiko_bot.offline import ese_audio_sync


def test_new_additions_precede_historical_audio_backfill():
    historical = {"song": {"id": 1, "open_day": "07/12/2002"}}
    new = {"song": {"id": 1545, "open_day": "11/19/2026"}}
    international = {"song": {"id": 1542, "open_day": "11/21/2026"}}
    unknown = {"song": {"id": 100001, "open_day": "-"}}
    assert sorted([historical, unknown, new, international], key=ese_audio_sync._sync_priority) == [international, new, historical, unknown]


def test_missing_declared_wave_never_uses_another_songs_audio(tmp_path):
    unrelated = tmp_path / "Chaos Time.ogg"
    unrelated.write_bytes(b"synthetic audio")
    assert ese_audio_sync._find_music_path(tmp_path, "Bubbly.ogg") is None
    assert ese_audio_sync._find_music_path(tmp_path, unrelated.name) == unrelated


def test_undeclared_wave_requires_one_unambiguous_audio_file(tmp_path):
    audio = tmp_path / "Bubbly.ogg"
    audio.write_bytes(b"synthetic audio")
    assert ese_audio_sync._find_music_path(tmp_path, None) == audio
    (tmp_path / "Chaos Time.ogg").write_bytes(b"another synthetic audio")
    assert ese_audio_sync._find_music_path(tmp_path, None) is None


def test_full_repair_replaces_existing_audio():
    mapping = {"1387_ONI.mp3": "Bubbly.tja_ONI.mp3"}
    existing = {"1387_ONI.mp3"}
    assert ese_audio_sync._required_uploads(mapping, 1387, "full", existing, existing, {"1387.mp3"}) == (
        existing, existing, {"1387.mp3"},
    )
    assert ese_audio_sync._required_uploads(mapping, 1387, "incremental", existing, existing, {"1387.mp3"}) == (
        set(), set(), set(),
    )
    assert ese_audio_sync._required_uploads(mapping, 1387, "incremental", set(), existing, set()) == (
        existing, set(), {"1387.mp3"},
    )


def test_catalog_audio_includes_international_new_song_when_other_enabled():
    songs = [{"id": 1, "shelf_status": 0}, {"id": 1542, "shelf_status": 1}, {"id": 100001, "shelf_status": 2}]
    assert list(ese_audio_sync._iter_on_shelf_songs(songs)) == songs[:1]
    assert list(ese_audio_sync._iter_on_shelf_songs(songs, include_other=True)) == songs


def test_metadata_substring_cannot_publish_another_songs_audio(tmp_path, monkeypatch):
    path = tmp_path / "Do-Dai.tja"
    path.write_text("TITLE:Do-Dai\nBPM:120\nCOURSE:Oni\nLEVEL:9\n#START\n1111,\n#END\n")
    matcher = ese_audio_sync._build_metadata_matcher(tmp_path, [ese_audio_sync._build_tja_record(path)])
    monkeypatch.setattr(ese_audio_sync, "select_metadata_candidate", lambda *args: (matcher["candidates"][0], {"score": 400, "reason": "scored"}))
    song = {"id": 1545, "song_name": "Kimi wa doko?", "song_name_jp": "君はドコ？", "level_4": 9, "shelf_status": 0}
    matched, skipped = ese_audio_sync._match_songs_with_metadata([song], tmp_path, matcher)
    assert matched == {}
    assert len(skipped) == 1
    assert skipped[0]["reason"] == "unverified_title"


def test_audio_upload_overwrites_instead_of_skipping_by_mtime(tmp_path, monkeypatch):
    calls = []
    def run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(ese_audio_sync, "_run", run)
    uploaded, failed = ese_audio_sync._upload_outputs("oss://synthetic/mix", {"1387_ONI.mp3": tmp_path / "audio.mp3"}, False)
    assert len(uploaded) == 1 and failed == []
    assert calls[0][:3] == ["ossutil", "cp", "-f"]


def test_failed_fetch_never_resets_managed_mirror(tmp_path, monkeypatch):
    monkeypatch.delenv("MIHOMO_PROXY", raising=False)
    commands = []
    def fail(cmd, *args, **kwargs):
        commands.append(cmd)
        raise RuntimeError("network request failed")
    monkeypatch.setattr(ese_audio_sync, "_run_repo_git", fail)
    with pytest.raises(RuntimeError, match="network request failed"):
        ese_audio_sync._update_managed_snapshot(tmp_path)
    assert len(commands) == 1 and commands[0][1] == "fetch"


def test_git_fetch_retries_through_mihomo_without_proxy_in_command(tmp_path, monkeypatch):
    proxy = "http://127.0.0.1:33233"
    monkeypatch.setenv("MIHOMO_PROXY", proxy)
    calls = []
    def run(cmd, *args, **kwargs):
        calls.append((cmd, kwargs))
        if len(calls) == 1:
            raise RuntimeError("network request failed")
        return subprocess.CompletedProcess(cmd, 0, stdout="abc\n", stderr="")
    monkeypatch.setattr(ese_audio_sync, "_run_repo_git", run)
    assert ese_audio_sync._update_managed_snapshot(tmp_path) is None
    assert calls[1][1]["env"]["https_proxy"] == proxy
    assert all(proxy not in " ".join(cmd) for cmd, _ in calls)


def test_history_recovery_refuses_worktree_changes(tmp_path, monkeypatch):
    commands = []
    def run(cmd, *args, **kwargs):
        commands.append(cmd)
        if cmd[1] == "merge":
            raise RuntimeError("fatal: refusing to merge unrelated histories")
        return subprocess.CompletedProcess(cmd, 0, stdout="abc\n", stderr="")
    monkeypatch.setattr(ese_audio_sync, "_run_repo_git", run)
    monkeypatch.setattr(ese_audio_sync, "_inspect_git_repo", lambda p: {"status": " M chart.tja"})
    with pytest.raises(RuntimeError, match="preserving the worktree"):
        ese_audio_sync._update_managed_snapshot(tmp_path)
    assert all(cmd[1] not in ("reset", "update-ref") for cmd in commands)


def test_run_repo_git_recovers_from_stale_index_lock(tmp_path: Path, monkeypatch):
    repo_path = tmp_path / "ESE_autosync"
    git_dir = repo_path / ".git"
    git_dir.mkdir(parents=True)
    lock_path = git_dir / "index.lock"
    lock_path.write_text("", encoding="utf-8")

    calls = []

    def fake_run(cmd, cwd=None, check=True, timeout=None):
        calls.append((tuple(cmd), cwd, check, timeout))
        if len(calls) == 1:
            raise RuntimeError(
                "command failed: git sparse-checkout init --cone\n"
                "stderr:\n"
                f"fatal: Unable to create '{lock_path}': File exists.\n"
                "Another git process seems to be running."
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="ok\n", stderr="")

    monkeypatch.setattr(ese_audio_sync, "_run", fake_run)
    monkeypatch.setattr(
        ese_audio_sync,
        "_find_git_processes_for_repo",
        lambda repo: [],
    )

    result = ese_audio_sync._run_repo_git(["git", "status", "--short"], repo_path)

    assert result.stdout == "ok\n"
    assert len(calls) == 2
    assert not lock_path.exists()


def test_ensure_sparse_checkout_skips_reconfigure_when_already_matches(monkeypatch):
    commands = []

    def fake_run_repo_git(cmd, repo_path, check=True, timeout=None):
        commands.append(tuple(cmd))
        if cmd[:4] == ["git", "config", "--bool", "core.sparseCheckout"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="true\n", stderr="")
        if cmd[:3] == ["git", "sparse-checkout", "list"]:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout="\n".join(ese_audio_sync.ESE_CATEGORY_DIRS) + "\n",
                stderr="",
            )
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr(ese_audio_sync, "_run_repo_git", fake_run_repo_git)

    changed = ese_audio_sync._ensure_sparse_checkout(Path("/tmp/ese"))

    assert changed is False
    assert commands == [
        ("git", "config", "--bool", "core.sparseCheckout"),
        ("git", "sparse-checkout", "list"),
    ]


def test_clone_ese_repo_uses_official_sparse_clone(tmp_path: Path, monkeypatch):
    commands = []
    repo_path = tmp_path / "ESE_autosync"

    def fake_run(cmd, cwd=None, check=True, timeout=None):
        commands.append((tuple(cmd), cwd))
        if cmd[:2] == ["git", "clone"]:
            repo_path.mkdir(parents=True, exist_ok=True)
            (repo_path / ".git").mkdir(parents=True, exist_ok=True)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(ese_audio_sync, "_run", fake_run)
    monkeypatch.setattr(
        ese_audio_sync,
        "_run_repo_git",
        lambda cmd, repo_path, check=True, timeout=None: subprocess.CompletedProcess(
            cmd,
            0,
            stdout="",
            stderr="",
        ),
    )
    monkeypatch.setattr(
        ese_audio_sync,
        "_ensure_sparse_checkout",
        lambda repo_path: False,
    )

    clone_info = ese_audio_sync._clone_ese_repo(repo_path)

    assert clone_info == {
        "clone_source": ese_audio_sync.ESE_REPO_URL,
        "seeded_from_local_repo": False,
    }
    assert commands[0][0] == (
        "git",
        "clone",
        "--depth",
        "1",
        "--branch",
        ese_audio_sync.ESE_BRANCH,
        "--filter=blob:none",
        "--sparse",
        ese_audio_sync.ESE_REPO_URL,
        str(repo_path),
    )


def _write_branch_tja(
    path: Path,
    branch_start: str,
    normal_notes: str,
    expert_notes: str,
    master_notes: str,
) -> None:
    path.write_text(
        "\n".join(
            [
                "TITLE:Branch test",
                "COURSE:Oni",
                "LEVEL:9",
                "#START",
                "1000,",
                branch_start,
                "#N",
                normal_notes,
                "#E",
                expert_notes,
                "#M",
                master_notes,
                "#BRANCHEND",
                "#END",
                "",
            ]
        ),
        encoding="utf-8",
    )


def test_branch_manifest_keeps_only_reachable_tetoris_path(tmp_path: Path):
    tja_path = tmp_path / "tetoris.tja"
    _write_branch_tja(
        tja_path,
        "#BRANCHSTART p,-2,-1",
        "1111,",
        "1111,",
        "1111,",
    )

    tracks = branch_audio_manifest.analyze_tja_branch_variants(tja_path)

    assert [group["labels"] for group in tracks["ONI"]] == [["达人"]]


def test_branch_manifest_merges_equal_reachable_paths(tmp_path: Path):
    tja_path = tmp_path / "two-path.tja"
    _write_branch_tja(
        tja_path,
        "#BRANCHSTART p,80,80",
        "1111,",
        "2222,",
        "1111,",
    )

    tracks = branch_audio_manifest.analyze_tja_branch_variants(tja_path)

    assert [group["labels"] for group in tracks["ONI"]] == [
        ["普通", "达人"]
    ]


def test_branch_manifest_requires_playable_drum_and_mix_assets(tmp_path: Path):
    tja_path = tmp_path / "assets.tja"
    _write_branch_tja(
        tja_path,
        "#BRANCHSTART p,80,80",
        "1111,",
        "2222,",
        "3333,",
    )
    candidate = {
        "song": {"id": 42},
        "tja_path": tja_path,
    }
    drum_objects = {
        "42_ONI_普通.mp3",
        "42_ONI_达人.mp3",
    }
    mix_objects = {
        "42_ONI_达人.mp3",
    }

    manifest = branch_audio_manifest.build_branch_audio_manifest(
        [candidate],
        drum_objects,
        mix_objects,
        source_revision="test",
    )

    assert [
        {
            "label": item["label"],
            "aliases": item["aliases"],
            "available": item["available"],
        }
        for item in manifest["songs"]["42"]["ONI"]
    ] == [
        {"label": "普通", "aliases": [], "available": False},
        {"label": "达人", "aliases": [], "available": True},
    ]
    assert manifest["stats"]["missingAssetGroupCount"] == 1
    assert manifest["stats"]["missingVariantCount"] == 1


def test_branch_manifest_keeps_course_across_double_and_single_charts(
    tmp_path: Path,
):
    tja_path = tmp_path / "double-then-single.tja"
    tja_path.write_text(
        "\n".join(
            [
                "TITLE:Double then single",
                "COURSE:Oni",
                "STYLE:Double",
                "#START P1",
                "1000,",
                "#END",
                "#START P2",
                "2000,",
                "#END",
                "STYLE:Single",
                "#START",
                "#BRANCHSTART p,50,80",
                "#N",
                "1000,",
                "#E",
                "2000,",
                "#M",
                "3000,",
                "#BRANCHEND",
                "#END",
                "",
            ]
        ),
        encoding="utf-8",
    )

    tracks = branch_audio_manifest.analyze_tja_branch_variants(tja_path)

    assert [variant["labels"] for variant in tracks["ONI"]] == [
        ["普通"],
        ["玄人"],
        ["达人"],
    ]


def test_metadata_matcher_resolves_same_title_by_chart_data(tmp_path: Path):
    short_path = tmp_path / "same-title-old.tja"
    current_path = tmp_path / "same-title-current.tja"
    for path, notes in (
        (short_path, "1111,"),
        (current_path, "11111111,"),
    ):
        path.write_text(
            "\n".join(
                [
                    "TITLEJA:同名歌曲",
                    "TITLE:Same title",
                    "BPM:120",
                    "COURSE:Oni",
                    "LEVEL:7",
                    "#START",
                    notes,
                    "#END",
                    "",
                ]
            ),
            encoding="utf-8",
        )

    records = [
        ese_audio_sync._build_tja_record(short_path),
        ese_audio_sync._build_tja_record(current_path),
    ]
    matcher = ese_audio_sync._build_metadata_matcher(tmp_path, records)
    song = {
        "id": 42,
        "song_name_jp": "同名歌曲",
        "song_name": "Same title",
        "bpm": "120",
        "level_4": 7,
        "max_combo": ["-", "-", "-", 8, "-"],
        "shelf_status": 0,
    }

    matched, skipped = ese_audio_sync._match_songs_with_metadata(
        [song],
        tmp_path,
        matcher,
    )

    assert skipped == []
    selected = next(iter(matched[42].values()))
    assert selected["tja_path"] == current_path
    assert selected["match_strategy"] == "metadata"


def test_bpmchange_comment_is_removed_only_in_staged_input(tmp_path):
    chart = tmp_path / 'test.tja'
    raw = b'BPM:118\r\n#BPMCHANGE 118 //23\r\n1000, //24\r\n'
    chart.write_bytes(raw)
    stage = ese_audio_sync._stage_song_inputs(chart, None, None, tmp_path / 'input')
    assert stage.read_bytes() == raw.replace(b' //23', b'')
    assert chart.read_bytes() == raw


def test_media_task_refuses_other_oss_prefixes_and_invalid_paths(monkeypatch):
    monkeypatch.setenv('TAIKO_DAILY_OSS', 'test')
    with pytest.raises(ValueError):
        ese_audio_sync._upload_outputs('oss://synthetic/pure', {'123.mp3': None}, True)
    with pytest.raises(ValueError):
        ese_audio_sync._upload_outputs(ese_audio_sync.OSS_PURE_AUDIO_PREFIX, {'../123.mp3': None}, True)


def test_published_revision_uses_no_git_and_workspace_is_temporary(tmp_path, monkeypatch):
    revision = tmp_path / 'revision'
    revision.write_text('a'*40)
    monkeypatch.setattr(ese_audio_sync, 'ESE_REVISION', revision)
    monkeypatch.setattr(ese_audio_sync, 'ESE_SYNC_REPO_PATH', tmp_path)
    monkeypatch.setattr(ese_audio_sync, '_clone_ese_repo', lambda target: target.mkdir())
    assert ese_audio_sync._ensure_ese_repo()['revision'] == 'a'*40
    with ese_audio_sync.temporary_checkout() as checkout:
        assert checkout != tmp_path and checkout.is_dir()
    assert not checkout.exists() and revision.is_file()
